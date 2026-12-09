"""Bridge synthetic demo amendments to Prompt 12–15 change-brief persistence."""

from __future__ import annotations

import os
import re
from functools import lru_cache
from typing import Any, Optional

from src.medical.workflow.change_brief_service import MedxChangeBriefService
from src.medical.workflow.comparator import SourceLifecycle
from src.medical.workflow.db import medx_demo_db_path
from src.medical.workflow.models import EvidenceRole, FindingReviewState
from src.medical.workflow.demo_constants import (
    CITED_TEXT,
    DEMO_SYNTHETIC_SEED,
    IMAGING_RECORD_ID,
    RECOMMENDATION_LINE,
)
from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.workflow.store import MedxWorkflowStore

_DEMO_SOURCE_ID = IMAGING_RECORD_ID
_DEMO_FINDING_ID = "find-nodule-rul-cb"
_DEMO_FINDING_REV_V1 = "find-rev-nodule-v1"
_DEMO_EDGE_REC = "edge-rec-demo"
_DEMO_EDGE_NODULE = "edge-nodule-demo"


def demo_change_brief_db_path() -> str:
    """Colocated SQLite for change-brief tables used by the synthetic MEDX demo."""
    raw = (os.environ.get("MEDX_WORKFLOW_DB_PATH") or "").strip()
    if raw:
        return raw
    demo = medx_demo_db_path()
    return str(demo.parent / "medx_change_brief.sqlite3")


def _fields_from_report_body(body: str) -> dict[str, str]:
    recommendation = RECOMMENDATION_LINE
    for line in body.splitlines():
        stripped = line.strip().lstrip("-").strip()
        if stripped.startswith("Recommend "):
            recommendation = stripped
            break
    impression = "Solitary pulmonary nodule, RUL."
    for line in body.splitlines():
        if "pulmonary nodule" in line.lower() and line.strip().startswith("-"):
            impression = line.strip().lstrip("-").strip()
            break
    return {
        "recommendation": recommendation,
        "impression": impression,
        "body": body,
    }


@lru_cache(maxsize=1)
def get_demo_change_brief_service() -> MedxChangeBriefService:
    return MedxChangeBriefService(MedxWorkflowStore(demo_change_brief_db_path()))


def demo_patient_id() -> str:
    return generate_synthetic_bundle(DEMO_SYNTHETIC_SEED).patient_id


def reset_demo_change_brief_store() -> None:
    path = demo_change_brief_db_path()
    if os.path.exists(path):
        os.remove(path)
    get_demo_change_brief_service.cache_clear()
    from src.medical.workflow.review_factory import reset_review_service_caches

    reset_review_service_caches()


def seed_demo_change_brief_baseline(*, report_body: str, clinician_id: str = "care-team-radiologist") -> dict[str, Any]:
    """Seed approved finding + source revision v1 aligned with demo imaging report."""
    svc = get_demo_change_brief_service()
    patient_id = demo_patient_id()
    fields = _fields_from_report_body(report_body)
    v1 = svc.accept_source_revision(
        patient_id=patient_id,
        source_id=_DEMO_SOURCE_ID,
        fields=fields,
        amendment_id=f"seed-amend-{patient_id[-8:]}",
    )
    svc.store.seed_finding_bundle(
        finding_id=_DEMO_FINDING_ID,
        patient_id=patient_id,
        finding_revision_id=_DEMO_FINDING_REV_V1,
        summary="Stable 8 mm RUL nodule; six-month CT surveillance per prior SYNTHETIC report.",
        review_state=FindingReviewState.APPROVED,
        clinician_id=clinician_id,
        rationale="Prior follow-up CT reviewed as stable; 6-month interval acceptable at time of review.",
        edges=[
            {
                "edge_id": _DEMO_EDGE_REC,
                "source_id": _DEMO_SOURCE_ID,
                "field_path": "recommendation",
                "span_anchor": None,
                "evidence_role": EvidenceRole.SUPPORTING.value,
                "pinned_source_revision_id": v1["revision_id"],
            },
            {
                "edge_id": _DEMO_EDGE_NODULE,
                "source_id": _DEMO_SOURCE_ID,
                "field_path": "body",
                "span_anchor": CITED_TEXT,
                "evidence_role": EvidenceRole.SUPPORTING.value,
                "pinned_source_revision_id": v1["revision_id"],
            },
        ],
    )
    return {
        "patient_id": patient_id,
        "source_id": _DEMO_SOURCE_ID,
        "revision_id": v1["revision_id"],
        "finding_revision_id": _DEMO_FINDING_REV_V1,
    }


def record_demo_report_amendment_in_change_brief(
    *,
    prior_body: str,
    new_body: str,
    predecessor_revision_id: Optional[str] = None,
    amendment_id: Optional[str] = None,
    lifecycle: SourceLifecycle = SourceLifecycle.ACTIVE,
) -> dict[str, Any]:
    """Accept amended imaging fields; impacts and proposals are derived by downstream services."""
    svc = get_demo_change_brief_service()
    patient_id = demo_patient_id()
    latest = svc.store.get_latest_source_revision(patient_id, _DEMO_SOURCE_ID)
    pred = predecessor_revision_id or (latest["revision_id"] if latest else None)
    fields = _fields_from_report_body(new_body)
    return svc.accept_source_revision(
        patient_id=patient_id,
        source_id=_DEMO_SOURCE_ID,
        fields=fields,
        predecessor_revision_id=pred,
        amendment_id=amendment_id,
        lifecycle=lifecycle,
    )


def latest_demo_source_revision_id() -> Optional[str]:
    svc = get_demo_change_brief_service()
    row = svc.store.get_latest_source_revision(demo_patient_id(), _DEMO_SOURCE_ID)
    return str(row["revision_id"]) if row else None


def demo_finding_constants() -> dict[str, str]:
    return {
        "finding_id": _DEMO_FINDING_ID,
        "finding_revision_v1": _DEMO_FINDING_REV_V1,
        "source_id": _DEMO_SOURCE_ID,
        "edge_rec": _DEMO_EDGE_REC,
        "edge_nodule": _DEMO_EDGE_NODULE,
    }