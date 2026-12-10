"""Scoped clinician-reviewed export — only attested findings and checkpoint metadata."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.hospital_acceptance.constants import EXPORT_SCHEMA
from src.medical.synthetic_case.constants import DEMO06_SOURCE_ADAPTER, WORKFLOW_FINDING_ID


def build_clinician_reviewed_export(
    *,
    patient_id: str,
    checkpoint_id: str,
    finding_detail: Dict[str, Any],
    review_record: Dict[str, Any],
    source_grants: Optional[set] = None,
) -> Dict[str, Any]:
    """Export omits model inference; includes only clinician-attested workflow rows."""
    grants = source_grants if source_grants is not None else {DEMO06_SOURCE_ADAPTER}
    edges: List[Dict[str, Any]] = []
    for edge in finding_detail.get("edges") or []:
        sid = str(edge.get("source_id") or DEMO06_SOURCE_ADAPTER)
        if sid not in grants:
            continue
        edges.append(
            {
                "evidence_revision_id": edge.get("evidence_revision_id"),
                "source_id": sid,
                "citation_label": edge.get("citation_label"),
            }
        )
    denied = not edges
    return {
        "export_schema": EXPORT_SCHEMA,
        "patient_id": patient_id,
        "checkpoint_id": checkpoint_id,
        "finding_id": WORKFLOW_FINDING_ID,
        "finding_revision_id": finding_detail.get("revision_id"),
        "clinician_review": {
            "review_id": review_record.get("review_id") or review_record.get("id"),
            "decision": review_record.get("decision", "accepted"),
            "reviewed_at": review_record.get("reviewed_at"),
        },
        "citations": edges,
        "export_denied": denied,
        "synthetic_only": True,
    }