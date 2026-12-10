"""Synthetic work inventory for site policy dry-run previews (demo sites only)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.federated_research.constants import SITE_ALPHA, SITE_BRAVO
from src.medical.site_policy.capabilities import SitePolicyCapability

# Demo task catalog — mirrors federated pilot and workflow rehearsal identifiers.
_SYNTHETIC_TASKS: Dict[str, List[Dict[str, Any]]] = {
    SITE_ALPHA: [
        {
            "task_id": "task-alpha-cohort-suppression-review",
            "kind": "research_aggregate",
            "queue": "site_research_release",
            "description": "Cohort eligible_count cell near suppression threshold",
        },
        {
            "task_id": "task-alpha-imaging-followup-queue",
            "kind": "obligation_follow_up",
            "queue": "clinician_inbox",
            "description": "Open imaging follow-up obligations",
        },
        {
            "task_id": "task-alpha-export-destination-audit",
            "kind": "federated_export",
            "queue": "export_reconciliation",
            "description": "Pending federated aggregate export envelope",
        },
    ],
    SITE_BRAVO: [
        {
            "task_id": "task-bravo-small-cell-watch",
            "kind": "research_aggregate",
            "queue": "site_research_release",
            "description": "Small-site suppression monitoring",
        },
        {
            "task_id": "task-bravo-referral-routing-eval",
            "kind": "specialist_referral",
            "queue": "routing_eval",
            "description": "Specialist routing eval harness slice",
        },
    ],
    "site-synthetic-hospital-01": [
        {
            "task_id": "task-hospital-fhir-intake-mapping",
            "kind": "fhir_intake",
            "queue": "staging_connector",
            "description": "FHIR staging mapping rehearsal",
        },
    ],
}


def tasks_for_site(site_id: str) -> List[Dict[str, Any]]:
    return [dict(t) for t in _SYNTHETIC_TASKS.get(site_id, [])]


def tasks_affected_by_capability(site_id: str, capability: SitePolicyCapability) -> List[str]:
    mapping = {
        SitePolicyCapability.COVERAGE: ("research_aggregate",),
        SitePolicyCapability.ACCESS_LIFECYCLE: ("obligation_follow_up",),
        SitePolicyCapability.EXPORT: ("federated_export",),
        SitePolicyCapability.REFERRAL: ("specialist_referral",),
        SitePolicyCapability.FHIR_CONFORMANCE: ("fhir_intake",),
        SitePolicyCapability.TERMINOLOGY: ("genomic_review",),
    }
    kinds = mapping.get(capability, ())
    return [t["task_id"] for t in tasks_for_site(site_id) if t.get("kind") in kinds]


def merge_follow_up_obligations(
    site_id: str,
    obligations: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    if not obligations:
        return []
    return [
        {
            "artifact_kind": "obligation",
            "artifact_id": ob.get("obligation_id"),
            "site_id": site_id,
            "status": ob.get("status"),
            "due_at": ob.get("due_at"),
            "policy_version": ob.get("policy_version"),
            "site_policy_release_ref": ob.get("site_policy_release_ref"),
        }
        for ob in obligations
    ]