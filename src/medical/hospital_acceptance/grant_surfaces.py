"""Probe current, historical, and export surfaces when a source grant is revoked."""

from __future__ import annotations

from typing import Any, Dict, Set

from src.medical.case.authz import MedxViewerGrants
from src.medical.synthetic_case.constants import DEMO06_SOURCE_ADAPTER
from src.medical.synthetic_case.service import SyntheticCaseService
from src.medical.hospital_acceptance.scoped_export import build_clinician_reviewed_export


def probe_revoked_source_surfaces(
    case: SyntheticCaseService,
    *,
    checkpoint_id: str,
    finding_detail: Dict[str, Any],
    review_record: Dict[str, Any],
    revoked_source: str = DEMO06_SOURCE_ADAPTER,
) -> Dict[str, Any]:
    """Mission: denied grants must redact replay without destroying audit checkpoint."""
    allowed = MedxViewerGrants(
        role="clinician",
        source_ids_allowed={revoked_source},
        denied_source_ids=set(),
    )
    denied = MedxViewerGrants(
        role="clinician",
        source_ids_allowed={revoked_source},
        denied_source_ids={revoked_source},
    )
    current = case.get_cited_finding()
    history_full = case.historical_snapshot_at_checkpoint(checkpoint_id, grants=allowed)
    history_revoked = case.historical_snapshot_at_checkpoint(checkpoint_id, grants=denied)
    full_ev = (history_full.get("chart") or {}).get("evidence") or {}
    rev_ev = (history_revoked.get("chart") or {}).get("evidence") or {}
    history_redacted = any(v.get("redacted") for v in rev_ev.values()) and not any(
        v.get("redacted") for v in full_ev.values()
    )
    export_allowed = build_clinician_reviewed_export(
        patient_id=str(finding_detail.get("patient_id") or ""),
        checkpoint_id=checkpoint_id,
        finding_detail=finding_detail,
        review_record=review_record,
        source_grants={revoked_source},
    )
    export_revoked = build_clinician_reviewed_export(
        patient_id=str(finding_detail.get("patient_id") or ""),
        checkpoint_id=checkpoint_id,
        finding_detail=finding_detail,
        review_record=review_record,
        source_grants=set(),
    )
    return {
        "current_detail_available": bool(current.get("finding_id")),
        "history_redacted_on_revoked_grant": history_redacted,
        "export_allowed_with_grant": not export_allowed.get("export_denied"),
        "export_denied_without_grant": bool(export_revoked.get("export_denied")),
    }