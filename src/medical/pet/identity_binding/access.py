"""Identity review disclosure rules — ambiguous bindings must not leak peer-patient evidence."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.pet.identity_binding.models import PatientIdentityMappingVersion


def chart_evidence_filter(
    revisions: List[dict[str, Any]],
    *,
    viewer_patient_id: str,
    ambiguous_upstream_ids: frozenset[str],
) -> List[dict[str, Any]]:
    """Remove revisions tied to ambiguous source patient ids from a patient chart view."""
    out: List[dict[str, Any]] = []
    for rev in revisions:
        upstream = str(rev.get("upstream_id") or rev.get("source_identifier") or "")
        bound_patient = str(rev.get("patient_id") or "")
        if bound_patient != viewer_patient_id:
            continue
        if upstream in ambiguous_upstream_ids:
            continue
        out.append(rev)
    return out


def historical_view_for_patient(
    *,
    internal_patient_id: str,
    mappings: List[PatientIdentityMappingVersion],
    resource_rows: List[dict[str, Any]],
    peer_patient_id: Optional[str],
) -> Dict[str, Any]:
    """
    When a binding was corrected, hide resources that belonged to the wrong patient
  even in historical replay for authorized viewers.
    """
    allowed_namespaces = {
        m.source_namespace
        for m in mappings
        if m.internal_patient_id == internal_patient_id and m.status == "confirmed"
    }
    withheld = 0
    visible: List[dict[str, Any]] = []
    for row in resource_rows:
        ns = str(row.get("source_namespace") or "")
        pid = str(row.get("patient_id") or "")
        if pid != internal_patient_id:
            withheld += 1
            continue
        if ns and allowed_namespaces and ns not in allowed_namespaces:
            withheld += 1
            continue
        if peer_patient_id and pid == peer_patient_id and internal_patient_id != peer_patient_id:
            withheld += 1
            continue
        visible.append(row)
    return {
        "internal_patient_id": internal_patient_id,
        "evidence": visible,
        "withheld_cross_patient_count": withheld,
        "disclosure_mode": "authorized_patient_scope",
    }


def restricted_queue_payload(evidence: dict[str, Any]) -> dict[str, Any]:
    """Strip cross-patient correlators from identity-review-queue payloads."""
    allowed = ("given_name_hash", "family_name_hash", "birth_date", "sex", "source_adapter_id")
    return {k: evidence[k] for k in allowed if k in evidence}