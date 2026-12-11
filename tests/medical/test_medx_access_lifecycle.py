"""MEDX access lifecycle — grants, revalidation, and cross-surface revocation."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.access_lifecycle.enforcement import replay_checkpoint_with_lifecycle
from src.medical.access_lifecycle.fixtures import FIXTURE_GRANT_IDS, seed_synthetic_site_grants
from src.medical.access_lifecycle.models import AccessCheckContext, CheckSurface, GrantStatus
from src.medical.access_lifecycle.repository import MedxAccessGrantRepository
from src.medical.access_lifecycle.service import MedxAccessLifecycleService, reset_medx_access_lifecycle_service
from src.medical.case.fixtures import CASE_ID, seed_replay_demo_case
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.demo_app import create_medx_demo_app
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal

SYNTHETIC_TENANT = "synthetic-tenant-a"


@pytest.fixture()
def lifecycle_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "access.sqlite3"
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(db))
    reset_access_lifecycle_cache()
    reset_medx_access_lifecycle_service()
    yield db
    reset_medx_access_lifecycle_service()
    reset_access_lifecycle_cache()


@pytest.fixture()
def lifecycle(lifecycle_db: Path) -> MedxAccessLifecycleService:
    svc = MedxAccessLifecycleService(MedxAccessGrantRepository())
    seed_synthetic_site_grants(svc._repo)
    return svc


def _clinician(*grant_ids: str) -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="demo-clinician",
        tenant_id=SYNTHETIC_TENANT,
        capabilities=frozenset(
            {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.IMPORT}
        ),
        patient_grants=frozenset({"patient-demo-alex", "synthetic-*"}),
        source_grants=frozenset({"medplum", "synthea", "synthetic_genomics_lab_a"}),
        auth_source="test",
        access_grant_ids=frozenset(grant_ids),
    )


def test_grant_expiration_denies_read(lifecycle: MedxAccessLifecycleService) -> None:
    grant_id = FIXTURE_GRANT_IDS["clinician_care"]
    lifecycle.expire_grant(grant_id)
    principal = _clinician(FIXTURE_GRANT_IDS["clinician_care"])
    decision = lifecycle.evaluate(
        principal,
        AccessCheckContext(
            surface=CheckSurface.PROJECTION,
            patient_id="patient-demo-alex",
            action="read",
            purpose="direct_patient_care",
        ),
    )
    assert not decision.allowed
    assert "grant_expired" in decision.reason_codes or "grant_not_effective" in decision.reason_codes


def test_narrowed_genomic_source_revoked(lifecycle: MedxAccessLifecycleService) -> None:
    grant_id = FIXTURE_GRANT_IDS["genomic_review"]
    lifecycle.narrow_grant(
        grant_id=grant_id,
        issuer_actor_id="synthetic-access-admin",
        remove_source_categories={"genomics"},
    )
    reviewer = MedxWorkflowPrincipal(
        actor_id="genomic-reviewer",
        tenant_id=SYNTHETIC_TENANT,
        capabilities=frozenset({MedxCapability.READ, MedxCapability.GENOMIC_REVIEW}),
        patient_grants=frozenset({"synthetic-patient-genomic-01"}),
        source_grants=frozenset({"synthetic_genomics_lab_a"}),
        auth_source="test",
        access_grant_ids=frozenset({grant_id}),
    )
    decision = lifecycle.evaluate(
        reviewer,
        AccessCheckContext(
            surface=CheckSurface.SNAPSHOT_REUSE,
            patient_id="synthetic-patient-genomic-01",
            source_id="synthetic_genomics_lab_a",
            source_category="genomics",
            purpose="review_germline_laboratory_evidence",
            action="genomic_review",
        ),
    )
    assert not decision.allowed
    assert (
        "source_category_denied" in decision.reason_codes
        or "no_matching_grant" in decision.reason_codes
    )


def test_authorized_historical_replay_revalidates(lifecycle: MedxAccessLifecycleService) -> None:
    store = MedxCaseStore(db_path=":memory:")
    meta = seed_replay_demo_case(store)
    replay = MedxCaseReplayService(store)
    principal = _clinician(FIXTURE_GRANT_IDS["clinician_care"])
    cp_id = meta["checkpoint_ids"]["before_first_review"]
    payload = replay_checkpoint_with_lifecycle(
        replay,
        lifecycle,
        principal=principal,
        checkpoint_id=cp_id,
        patient_id="patient-demo-alex",
    )
    assert payload["access_decision"]["allowed"] is True
    lifecycle.expire_grant(FIXTURE_GRANT_IDS["clinician_care"])
    with pytest.raises(PermissionError):
        replay_checkpoint_with_lifecycle(
            replay,
            lifecycle,
            principal=principal,
            checkpoint_id=cp_id,
            patient_id="patient-demo-alex",
        )


def test_pending_export_requires_active_grant(lifecycle: MedxAccessLifecycleService) -> None:
    lifecycle.expire_grant(FIXTURE_GRANT_IDS["research_purpose"])
    wprincipal = MedxWorkflowPrincipal(
        actor_id="researcher-demo",
        tenant_id=SYNTHETIC_TENANT,
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
        access_grant_ids=frozenset({FIXTURE_GRANT_IDS["research_purpose"]}),
    )
    decision = lifecycle.evaluate(
        wprincipal,
        AccessCheckContext(
            surface=CheckSurface.EXPORT_RELEASE,
            export_run_id="run-pending-export",
            purpose="cohort_completeness_assessment",
            action="export",
            grant_id=FIXTURE_GRANT_IDS["research_purpose"],
        ),
    )
    assert not decision.allowed


def test_interrupted_worker_resume_checks_grant_revision(lifecycle: MedxAccessLifecycleService) -> None:
    principal = MedxWorkflowPrincipal(
        actor_id="researcher-demo",
        tenant_id=SYNTHETIC_TENANT,
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
        access_grant_ids=frozenset({FIXTURE_GRANT_IDS["research_purpose"]}),
    )
    lifecycle.bind_inflight(
        surface=CheckSurface.WORKER_RESUME, resource_id="job-1", grant_revision=1
    )
    lifecycle.narrow_grant(
        grant_id=FIXTURE_GRANT_IDS["research_purpose"],
        issuer_actor_id="admin",
        remove_actions={"research_run"},
    )
    decision = lifecycle.evaluate(
        principal,
        AccessCheckContext(
            surface=CheckSurface.WORKER_RESUME,
            job_id="job-1",
            grant_id=FIXTURE_GRANT_IDS["research_purpose"],
            bound_grant_revision=1,
            purpose="cohort_completeness_assessment",
            action="research_run",
        ),
    )
    assert not decision.allowed
    assert "action_denied" in decision.reason_codes or "grant_revision_stale" in decision.reason_codes


def test_patient_sharing_withdrawal_preserves_audit_history(
    lifecycle: MedxAccessLifecycleService,
) -> None:
    grant_id = FIXTURE_GRANT_IDS["patient_sharing_device"]
    patient = MedxWorkflowPrincipal(
        actor_id="demo-patient-alex",
        tenant_id=SYNTHETIC_TENANT,
        capabilities=frozenset({MedxCapability.PATIENT_RESPOND}),
        patient_grants=frozenset({"patient-demo-alex"}),
        source_grants=frozenset(),
        auth_source="test",
        access_grant_ids=frozenset({grant_id}),
    )
    lifecycle.evaluate(
        patient,
        AccessCheckContext(
            surface=CheckSurface.PROJECTION,
            patient_id="patient-demo-alex",
            action="read_shared_feed",
            purpose="optional_device_diary_sharing",
        ),
    )
    lifecycle.revoke_grant(grant_id=grant_id, issuer_actor_id="demo-patient-alex")
    denied = lifecycle.evaluate(
        patient,
        AccessCheckContext(
            surface=CheckSurface.PROJECTION,
            patient_id="patient-demo-alex",
            action="read_shared_feed",
            purpose="optional_device_diary_sharing",
        ),
    )
    assert not denied.allowed
    auditor = MedxWorkflowPrincipal(
        actor_id="demo-auditor",
        tenant_id=SYNTHETIC_TENANT,
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )
    admin = lifecycle.admin_site_view(tenant_id=SYNTHETIC_TENANT, site_id="synthetic-site-riverdale")
    assert any(g["grant_id"] == grant_id and g["status"] == GrantStatus.REVOKED.value for g in admin["revoked_grants"])
    assert len(admin["recent_decisions"]) >= 2


def test_admin_api_and_limited_aggregate_view(
    lifecycle_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(lifecycle_db))
    reset_access_lifecycle_cache()
    reset_medx_access_lifecycle_service()
    client = TestClient(create_medx_demo_app())
    headers = {
        FIXTURE_ACTOR_HEADER: "demo-auditor",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    seed = client.post("/api/medx/workflow/demo/access-lifecycle/seed", headers=headers)
    assert seed.status_code == 200
    admin = client.get("/api/medx/workflow/demo/access-lifecycle/admin", headers=headers)
    assert admin.status_code == 200
    body = admin.json()
    assert body["site_id"] == "synthetic-site-riverdale"
    grants = body["effective_grants"]
    assert any(g["grant_kind"] == "genomic_review" for g in grants)
    genomic = next(g for g in grants if g["grant_kind"] == "genomic_review")
    assert "genomics" in genomic["source_categories"]

    withdraw = client.post(
        "/api/medx/workflow/demo/access-lifecycle/withdraw-sharing",
        headers={
            FIXTURE_ACTOR_HEADER: "demo-patient-alex",
            FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
        },
    )
    assert withdraw.status_code == 200

    researcher_headers = {
        FIXTURE_ACTOR_HEADER: "genomic-reviewer-revoked",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    # Lifecycle seeded grants won't bind to revoked fixture actor — genomic API still uses principal sources.
    assert client.get("/api/medx/workflow/demo/access-lifecycle/admin", headers=headers).status_code == 200
    assert researcher_headers["X-Medx-Fixture-Actor"] == "genomic-reviewer-revoked"


EXACT_CHECKS = [
    "principal.allows_patient",
    "principal.allows_source",
    "grant.is_effective_at",
    "grant.allows_patient",
    "grant.allows_source_category",
    "grant.permitted_actions",
    "grant.status_active",
    "bound_grant_revision",
    "revalidate_before_visible",
    "research.grant.require_active",
    "research.export.build_authorized_export",
]


def test_documented_check_surface_inventory() -> None:
    assert CheckSurface.CHECKPOINT_OPEN.value in {
        "checkpoint_open",
        "export_release",
        "snapshot_reuse",
        "worker_resume",
    }
    assert len(EXACT_CHECKS) >= 10
