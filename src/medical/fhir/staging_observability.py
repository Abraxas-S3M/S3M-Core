"""Operator observability for MEDX FHIR staging connector — no patient evidence in payloads."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.staging_config import connector_enabled, load_fhir_staging_local_config
from src.medical.fhir.staging_operator_snapshot import build_operator_site_snapshot


def _parse_ts(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw.replace("Z", "+00:00")
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def build_staging_observability_snapshot(
    checkpoint: MedxFhirStagingCheckpointStore,
) -> Dict[str, Any]:
    cfg = load_fhir_staging_local_config()
    state = checkpoint.get_connector_state()
    pending = checkpoint.list_pending()
    failed = checkpoint.list_failed_batches()
    now = datetime.now(timezone.utc)
    oldest_pending_age: Optional[float] = None
    if pending:
        ages: List[float] = []
        for row in pending:
            ts = _parse_ts(str(row.get("enqueued_at") or ""))
            if ts:
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                ages.append((now - ts).total_seconds())
        if ages:
            oldest_pending_age = max(ages)
    pilot = cfg.get("pilot") or {}
    site_id = str(pilot.get("site_id") or "")
    site_conformance: Dict[str, Any] = {}
    if site_id:
        row = checkpoint.get_site_conformance(site_id)
        if row:
            site_conformance = {
                "configured_contract_version": row.get("configured_contract_version"),
                "verified_contract_version": row.get("verified_contract_version"),
                "conformance_digest": row.get("conformance_digest"),
                "contract_review_status": row.get("contract_review_status"),
            }
    legacy = {
        "profile_id": str(cfg.get("profile_id") or ""),
        "site_id": site_id,
        "site_conformance": site_conformance,
        "operational_status": str(cfg.get("operational_status") or "unknown"),
        "connector_enabled": connector_enabled(),
        "processing_stage": str(state.get("processing_stage") or "idle"),
        "last_successful_sync_at": state.get("last_successful_sync_at"),
        "last_cursor": state.get("last_cursor"),
        "queue_depth": len(pending),
        "oldest_pending_age_seconds": oldest_pending_age,
        "failed_batches": failed,
        "pending_items": [
            {
                "pending_id": row.get("pending_id"),
                "page_id": row.get("page_id"),
                "reason_code": row.get("reason_code"),
                "enqueued_at": row.get("enqueued_at"),
            }
            for row in pending
        ],
    }
    operator_site = build_operator_site_snapshot(checkpoint)
    return {**legacy, "operator_site": operator_site}