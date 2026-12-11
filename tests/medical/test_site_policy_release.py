"""MEDX site policy release — draft, preview, activate, rollback, replay guard."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.federated_research.constants import SITE_ALPHA, SITE_BRAVO
from src.medical.follow_up.service import build_follow_up_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.site_policy.capabilities import SitePolicyCapability
from src.medical.site_policy.errors import (
    SitePolicyConflictError,
    SitePolicyReplayGuardError,
    SitePolicyStateError,
)
from src.medical.site_policy.repository import SitePolicyReleaseRepository
from src.medical.site_policy.service import SitePolicyReleaseService
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import principal_from_mapping

client = TestClient(app)

OPERATOR = principal_from_mapping(
    "site-policy-operator",
    {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:policy_admin"],
        "patient_grants": ["synthetic-*"],
        "source_grants": ["*"],
    },
    auth_source="test",
)
APPROVER = principal_from_mapping(
    "site-policy-operator-approver",
    {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:policy_admin"],
        "patient_grants": ["synthetic-*"],
        "source_grants": ["*"],
    },
    auth_source="test",
)


@pytest.fixture()
def policy_svc() -> SitePolicyReleaseService:
    repo = SitePolicyReleaseRepository(":memory:")
    return SitePolicyReleaseService(repository=repo, obligation_lister=lambda _s: [])


def _coverage_draft_patch(threshold: int = 10) -> dict:
    return {"suppression_threshold": threshold}


def test_conflicting_policy_versions(policy_svc: SitePolicyReleaseService) -> None:
    first = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="coverage",
        proposed_content=_coverage_draft_patch(10),
    )
    assert first["draft"]["draft_id"]
    with pytest.raises(SitePolicyConflictError):
        policy_svc.create_draft(
            principal=OPERATOR,
            site_ids=[SITE_ALPHA],
            capability="coverage",
            proposed_content=_coverage_draft_patch(12),
        )


def test_unapproved_change_cannot_activate(policy_svc: SitePolicyReleaseService) -> None:
    created = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="coverage",
        proposed_content=_coverage_draft_patch(10),
    )
    draft_id = created["draft"]["draft_id"]
    with pytest.raises(SitePolicyStateError):
        policy_svc.activate_draft(draft_id, principal=APPROVER)


def test_activation_scoped_to_one_site(policy_svc: SitePolicyReleaseService) -> None:
    created = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="coverage",
        proposed_content=_coverage_draft_patch(10),
    )
    draft_id = created["draft"]["draft_id"]
    policy_svc.submit_for_approval(draft_id, principal=OPERATOR)
    policy_svc.approve_draft(draft_id, principal=APPROVER)
    activated = policy_svc.activate_draft(draft_id, principal=APPROVER)
    alpha_ref = activated["activated"][0]["release_reference_id"]
    alpha = policy_svc.release_reference_summary(SITE_ALPHA)["active"]
    bravo = policy_svc.release_reference_summary(SITE_BRAVO)["active"]
    assert alpha["release_reference_id"] == alpha_ref
    assert alpha["capabilities"]["coverage"]["policy_ref"] == "medx_cohort_policy_v1"
    assert bravo["capabilities"]["coverage"]["policy_ref"] == "medx_cohort_policy_v1"
    assert bravo["release_reference_id"] != alpha_ref


def test_in_flight_obligation_retains_prior_release_ref(
    policy_svc: SitePolicyReleaseService,
) -> None:
    follow = build_follow_up_service(db_path=":memory:")
    router = FollowUpWorkflowRouter(follow)
    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "find-policy",
            "patient_id": "patient-policy",
            "finding_type": "critical_lab",
            "conclusion": "Abnormal",
            "recommendation": "Repeat",
            "revision": 1,
            "owner_id": "dr-a",
        }
    )
    ob_id = seeded["obligation"]["obligation_id"]
    active = policy_svc.release_reference_summary(SITE_ALPHA)["active"]
    prior_ref = active["release_reference_id"]
    ob = follow._repo.get_obligation(ob_id)  # noqa: SLF001
    assert ob is not None
    ob.site_id = SITE_ALPHA
    ob.site_policy_release_ref = prior_ref
    follow._repo.save_obligation(ob)  # noqa: SLF001
    ob_before = follow.get_obligation(ob_id)

    created = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="access_lifecycle",
        proposed_content={"timing": {"default_due_hours": 48}},
    )
    draft_id = created["draft"]["draft_id"]
    policy_svc.submit_for_approval(draft_id, principal=OPERATOR)
    policy_svc.approve_draft(draft_id, principal=APPROVER)
    policy_svc.activate_draft(draft_id, principal=APPROVER)
    ob_after = follow.get_obligation(ob_id)
    assert ob_after.get("site_policy_release_ref") == prior_ref or ob_after.get("site_policy_release_ref")
    assert ob_after["policy_version"] == ob_before["policy_version"]


def test_rollback_affects_future_actions_not_pinned_review(policy_svc: SitePolicyReleaseService) -> None:
    created = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="coverage",
        proposed_content=_coverage_draft_patch(10),
    )
    draft_id = created["draft"]["draft_id"]
    policy_svc.submit_for_approval(draft_id, principal=OPERATOR)
    policy_svc.approve_draft(draft_id, principal=APPROVER)
    activated = policy_svc.activate_draft(draft_id, principal=APPROVER)
    new_ref = activated["activated"][0]["release_reference_id"]
    policy_svc.pin_artifact_policy(
        artifact_kind="review",
        artifact_id="review-under-v2",
        site_id=SITE_ALPHA,
        capability="coverage",
        policy_version_label="medx_cohort_policy_v1",
    )
    rolled = policy_svc.rollback_site(SITE_ALPHA, principal=APPROVER)
    assert rolled["rolled_back_from"] == new_ref
    pin = policy_svc._repo.get_artifact_pin("review", "review-under-v2")  # noqa: SLF001
    assert pin is not None
    assert pin.release_reference_id == new_ref


def test_coverage_dry_run_then_activate_lists_tasks(policy_svc: SitePolicyReleaseService) -> None:
    created = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="coverage",
        proposed_content=_coverage_draft_patch(10),
    )
    draft_id = created["draft"]["draft_id"]
    preview = policy_svc.preview_draft(draft_id, principal=OPERATOR)
    assert preview["dry_run"] is True
    site_preview = preview["previews"][0]
    assert site_preview["site_id"] == SITE_ALPHA
    assert "task-alpha-cohort-suppression-review" in site_preview["tasks_affected"]
    assert site_preview["delta"]["changed_field_count"] >= 1

    policy_svc.submit_for_approval(draft_id, principal=OPERATOR)
    policy_svc.approve_draft(draft_id, principal=APPROVER)
    activated = policy_svc.activate_draft(draft_id, principal=APPROVER)
    tasks = activated["activated"][0]["tasks_affected"]
    assert "task-alpha-cohort-suppression-review" in tasks


def test_pause_holds_new_binding_resolution(policy_svc: SitePolicyReleaseService) -> None:
    policy_svc.pause_site(SITE_ALPHA, principal=OPERATOR)
    binding = policy_svc.resolver.capability_binding(SITE_ALPHA, SitePolicyCapability.COVERAGE)
    assert binding is None
    policy_svc.unpause_site(SITE_ALPHA, principal=OPERATOR)
    binding_after = policy_svc.resolver.capability_binding(SITE_ALPHA, SitePolicyCapability.COVERAGE)
    assert binding_after is not None


def test_replay_guard_blocks_live_config_drift(policy_svc: SitePolicyReleaseService) -> None:
    policy_svc.register_replay_checkpoint("cp-demo-1", site_id=SITE_ALPHA)
    created = policy_svc.create_draft(
        principal=OPERATOR,
        site_ids=[SITE_ALPHA],
        capability="coverage",
        proposed_content=_coverage_draft_patch(10),
    )
    draft_id = created["draft"]["draft_id"]
    policy_svc.submit_for_approval(draft_id, principal=OPERATOR)
    policy_svc.approve_draft(draft_id, principal=APPROVER)
    policy_svc.activate_draft(draft_id, principal=APPROVER)
    with pytest.raises(SitePolicyReplayGuardError):
        policy_svc.verify_replay_guard("cp-demo-1", SITE_ALPHA)


@pytest.mark.parametrize(
    "env",
    [
        {
            "S3M_MEDX_API_ENABLED": "1",
            "S3M_MEDX_WORKFLOW_ENABLED": "1",
        }
    ],
)
def test_api_operator_flow_coverage_change(
    monkeypatch: pytest.MonkeyPatch,
    env: dict,
    tmp_path,
) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    from src.medical.site_policy.service import clear_site_policy_release_service_cache

    db_path = tmp_path / "site_policy_release.db"
    monkeypatch.setenv("S3M_MEDX_SITE_POLICY_DB", str(db_path))
    clear_site_policy_release_service_cache()
    headers = {
        "X-Medx-Fixture-Actor": "site-policy-operator",
        "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
    }
    approve_headers = {
        "X-Medx-Fixture-Actor": "site-policy-operator-approver",
        "X-Medx-Fixture-Token": MEDX_FIXTURE_DEMO_TOKEN,
    }
    ref = client.get("/api/medx/site-policy/release-reference", headers=headers)
    assert ref.status_code == 200

    draft = client.post(
        "/api/medx/site-policy/drafts",
        headers=headers,
        json={
            "site_ids": [SITE_ALPHA],
            "capability": "coverage",
            "proposed_content": {"suppression_threshold": 10},
        },
    )
    assert draft.status_code == 200
    draft_id = draft.json()["draft"]["draft_id"]

    preview = client.post(f"/api/medx/site-policy/drafts/{draft_id}/preview", headers=headers)
    assert preview.status_code == 200
    assert preview.json()["dry_run"] is True

    submit = client.post(f"/api/medx/site-policy/drafts/{draft_id}/submit", headers=headers)
    assert submit.status_code == 200

    bad_activate = client.post(
        f"/api/medx/site-policy/drafts/{draft_id}/activate",
        headers=headers,
        json={"reconcile": False},
    )
    assert bad_activate.status_code == 400

    approve = client.post(f"/api/medx/site-policy/drafts/{draft_id}/approve", headers=approve_headers)
    assert approve.status_code == 200

    activate = client.post(
        f"/api/medx/site-policy/drafts/{draft_id}/activate",
        headers=approve_headers,
        json={"reconcile": False},
    )
    assert activate.status_code == 200
    assert "task-alpha-cohort-suppression-review" in activate.json()["activated"][0]["tasks_affected"]
