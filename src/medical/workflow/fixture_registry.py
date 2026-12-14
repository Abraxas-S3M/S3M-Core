"""Fixture identities for isolated MEDX workflow demo — not accepted on non-demo routes."""

from __future__ import annotations

from typing import Dict, Optional

from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping

# Demo-only shared token; fixture headers are rejected outside /workflow/demo/* handlers.
MEDX_FIXTURE_DEMO_TOKEN = "medx-synthetic-fixture-v1"

_FIXTURE_ACTORS: Dict[str, dict] = {
    "care-team-imaging-lead": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment", "medx:operational_metrics"],
        "operational_care_team_id": "imaging-followup-alpha",
        "patient_grants": ["synthetic-*", "patient-demo-*", "patient-syn-radiology-06"],
        "source_grants": ["medplum", "synthetic-radiology-pacs"],
    },
    "care-team-radiologist": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment"],
        "operational_care_team_id": "imaging-followup-alpha",
        "patient_grants": [
            "synthetic-*",
            "patient-demo-*",
            "patient-syn-radiology-06",
            "patient-referral-episode-06",
        ],
        "source_grants": [
            "medplum",
            "ohif",
            "medplum_synthetic_staging",
            "synthetic-radiology-pacs",
            "synthetic-curated-germline-panel",
        ],
    },
    "genomic-reviewer": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:genomic_review", "medx:import"],
        "access_grant_ids": ["grant-synth-genomic-review"],
        "patient_grants": ["synthetic-patient-genomic-*"],
        "source_grants": ["synthetic_genomics_lab_a", "synthetic_genomics_lab_b"],
    },
    "genomic-reviewer-revoked": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:genomic_review"],
        "patient_grants": ["synthetic-patient-genomic-*"],
        "source_grants": ["synthetic_genomics_lab_a"],
    },
    "receiving-clinic-pulmonary": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment"],
        "patient_grants": ["patient-referral-episode-06"],
        "source_grants": ["synthetic-radiology-pacs"],
    },
    "care-team-coordinator": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment"],
        "operational_care_team_id": "imaging-followup-alpha",
        "patient_grants": ["synthetic-*", "patient-demo-*", "patient-syn-radiology-06"],
        "source_grants": [
            "medplum",
            "ohif",
            "medplum_synthetic_staging",
            "synthetic-radiology-pacs",
            "synthetic-curated-germline-panel",
        ],
    },
    "demo-clinician": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:patient_read", "medx:review", "medx:assignment", "medx:import"],
        "access_grant_ids": ["grant-synth-clinician-care"],
        "patient_grants": ["synthetic-*", "patient-demo-*", "patient-wl-*", "patient-syn-radiology-06"],
        "source_grants": [
            "medplum",
            "ohif",
            "medplum_synthetic_staging",
            "synthetic-radiology-pacs",
            "medx.patient_companion",
            "*",
        ],
    },
    "care-team-revoked-imaging": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review"],
        "patient_grants": ["synthetic-*", "patient-demo-*", "patient-syn-radiology-06"],
        "source_grants": ["medplum"],
    },
    "care-team-genetics": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review", "medx:assignment"],
        "patient_grants": ["synthetic-*", "patient-demo-*", "patient-demo-genomics-*"],
        "source_grants": ["synthetic-curated-germline-panel", "synthetic-reference-lab"],
    },
    "care-team-revoked-genetics": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review"],
        "patient_grants": ["synthetic-*", "patient-demo-genomics-*"],
        "source_grants": ["synthetic-reference-lab"],
    },
    "demo-auditor": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:review"],
        "patient_grants": ["synthetic-*"],
        "source_grants": ["*"],
    },
    "demo-import": {
        "tenant_id": "synthetic-tenant-b",
        "capabilities": ["medx:read", "medx:import"],
        "patient_grants": ["synthetic-73475cb40a56"],
        "source_grants": ["monai"],
    },
    "demo-operator": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:import", "medx:assignment"],
        "patient_grants": ["synthetic-*", "patient-demo-*"],
        "source_grants": ["*"],
    },
    "synthetic-patient-demo": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:patient-contribute", "medx:patient_respond"],
        "patient_grants": [],
        "source_grants": ["medx.patient_companion"],
    },
    "synthetic-patient-other": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:patient-contribute", "medx:patient_respond"],
        "patient_grants": [],
        "source_grants": ["medx.patient_companion"],
    },
    "demo-patient-alex": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:patient_respond"],
        "access_grant_ids": ["grant-synth-patient-contribute", "grant-synth-sharing-device"],
        "patient_grants": ["patient-demo-alex"],
        "source_grants": [],
    },
    "compliance-officer": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:audit_read", "medx:compliance"],
        "patient_grants": ["synthetic-*"],
        "source_grants": ["*"],
    },
    "site-policy-operator": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:policy_admin", "medx:audit_read", "medx:compliance"],
        "patient_grants": ["synthetic-*"],
        "source_grants": ["*"],
    },
    "site-policy-operator-approver": {
        "tenant_id": "synthetic-tenant-a",
        "capabilities": ["medx:read", "medx:policy_admin"],
        "patient_grants": ["synthetic-*"],
        "source_grants": ["*"],
    },
}


def fixture_operational_care_team(actor_id: str) -> Optional[str]:
    mapping = _FIXTURE_ACTORS.get((actor_id or "").strip()) or {}
    team = mapping.get("operational_care_team_id")
    return str(team).strip() if team else None


def resolve_fixture_principal(actor_id: str, token: str) -> Optional[MedxWorkflowPrincipal]:
    if (token or "").strip() != MEDX_FIXTURE_DEMO_TOKEN:
        return None
    aid = (actor_id or "").strip()
    mapping = _FIXTURE_ACTORS.get(aid)
    if mapping is None:
        return None
    return principal_from_mapping(aid, mapping, auth_source="medx_fixture_demo")