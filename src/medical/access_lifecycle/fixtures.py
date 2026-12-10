"""Seed synthetic Riverdale site grants for clinician, patient, genomic, and research paths."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict
from uuid import uuid4

from src.medical.access_lifecycle.models import GrantKind, GrantStatus, MedxAccessGrantRevision
from src.medical.access_lifecycle.policy import load_access_lifecycle_policy
from src.medical.access_lifecycle.repository import MedxAccessGrantRepository


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _future_iso(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _past_iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


FIXTURE_GRANT_IDS: Dict[str, str] = {
    "clinician_care": "grant-synth-clinician-care",
    "patient_contribution": "grant-synth-patient-contribute",
    "genomic_review": "grant-synth-genomic-review",
    "research_purpose": "grant-synth-research-cohort",
    "patient_sharing_device": "grant-synth-sharing-device",
}


def seed_synthetic_site_grants(repo: MedxAccessGrantRepository) -> Dict[str, str]:
    """Idempotent fixture seed — new revision only when head missing."""
    policy = load_access_lifecycle_policy()
    site = policy.get("site") or {}
    site_id = str(site.get("id") or "synthetic-site-riverdale")
    tenant_id = str(site.get("tenant_id") or "synthetic-tenant-a")
    recorded = _now_iso()
    effective_from = _past_iso(30)

    seeds = [
        (
            FIXTURE_GRANT_IDS["clinician_care"],
            GrantKind.CLINICIAN_CARE,
            "demo-clinician",
            frozenset({"synthetic-*", "patient-demo-*"}),
            frozenset({"clinical_documentation", "laboratory", "imaging", "patient_companion"}),
            "direct_patient_care",
            frozenset({"read", "review", "import"}),
            GrantStatus.ACTIVE,
            None,
            {
                "policy_id": policy.get("policy_id"),
                "policy_version": policy.get("policy_version"),
                "basis": "synthetic_care_team_assignment",
            },
        ),
        (
            FIXTURE_GRANT_IDS["patient_contribution"],
            GrantKind.PATIENT_CONTRIBUTION,
            "demo-patient-alex",
            frozenset({"patient-demo-alex"}),
            frozenset({"patient_companion"}),
            "patient_reported_outcome",
            frozenset({"contribute", "read_own"}),
            GrantStatus.ACTIVE,
            None,
            {
                "policy_id": policy.get("policy_id"),
                "basis": "patient_initiated_contribution_fixture",
            },
        ),
        (
            FIXTURE_GRANT_IDS["genomic_review"],
            GrantKind.GENOMIC_REVIEW,
            "genomic-reviewer",
            frozenset({"synthetic-patient-genomic-*", "patient-demo-genomics-*"}),
            frozenset({"genomics"}),
            "review_germline_laboratory_evidence",
            frozenset({"read", "genomic_review"}),
            GrantStatus.ACTIVE,
            _future_iso(90),
            {
                "policy_id": policy.get("policy_id"),
                "basis": "restricted_genomics_panel_approval",
                "restricted_source_scope": ["synthetic_genomics_lab_a", "synthetic_genomics_lab_b"],
            },
        ),
        (
            FIXTURE_GRANT_IDS["research_purpose"],
            GrantKind.RESEARCH_PURPOSE,
            "researcher-demo",
            frozenset({"*"}),
            frozenset({"federated_aggregate"}),
            "cohort_completeness_assessment",
            frozenset({"research_run", "aggregate_read", "export"}),
            GrantStatus.ACTIVE,
            _future_iso(180),
            {
                "policy_id": policy.get("policy_id"),
                "basis": "irb_synthetic_study_approval",
                "study_approval_id": "approval-synth-cohort-v1",
            },
        ),
        (
            FIXTURE_GRANT_IDS["patient_sharing_device"],
            GrantKind.PATIENT_SHARING,
            "demo-patient-alex",
            frozenset({"patient-demo-alex"}),
            frozenset({"wearable"}),
            "optional_device_diary_sharing",
            frozenset({"share_opt_in", "read_shared_feed"}),
            GrantStatus.ACTIVE,
            _future_iso(365),
            {
                "policy_id": policy.get("policy_id"),
                "basis": "patient_optional_sharing_consent",
                "scope": "device",
            },
        ),
    ]

    for (
        grant_id,
        kind,
        subject,
        patients,
        categories,
        purpose,
        actions,
        status,
        until,
        basis,
    ) in seeds:
        if repo.latest_revision(grant_id) is not None:
            continue
        repo.append_revision(
            MedxAccessGrantRevision(
                grant_id=grant_id,
                revision=1,
                grant_kind=kind,
                tenant_id=tenant_id,
                site_id=site_id,
                subject_actor_id=subject,
                patient_scope=patients,
                source_categories=categories,
                allowed_purpose=purpose,
                permitted_actions=actions,
                issuer_actor_id="synthetic-access-admin",
                effective_from=effective_from,
                effective_until=until,
                status=status,
                decision_basis=basis,
                recorded_at=recorded,
            )
        )
    return dict(FIXTURE_GRANT_IDS)


def append_expired_fixture_grant(repo: MedxAccessGrantRepository) -> str:
    """Grant used only in tests — always short-lived."""
    grant_id = f"grant-expired-{uuid4().hex[:8]}"
    policy = load_access_lifecycle_policy()
    site = policy.get("site") or {}
    repo.append_revision(
        MedxAccessGrantRevision(
            grant_id=grant_id,
            revision=1,
            grant_kind=GrantKind.CLINICIAN_CARE,
            tenant_id=str(site.get("tenant_id") or "synthetic-tenant-a"),
            site_id=str(site.get("id") or "synthetic-site-riverdale"),
            subject_actor_id="expired-clinician-fixture",
            patient_scope=frozenset({"patient-demo-alex"}),
            source_categories=frozenset({"laboratory"}),
            allowed_purpose="direct_patient_care",
            permitted_actions=frozenset({"read"}),
            issuer_actor_id="synthetic-access-admin",
            effective_from=_past_iso(10),
            effective_until=_past_iso(1),
            status=GrantStatus.EXPIRED,
            decision_basis={"basis": "test_expiration"},
            recorded_at=_now_iso(),
        )
    )
    return grant_id