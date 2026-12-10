"""Unified operator snapshot: connector cursor, handoff queue, and per-site measurements."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.staging_config import (
    connector_enabled,
    load_fhir_staging_local_config,
    operator_rehearsal_block,
    resolve_operator_paths,
    staging_profile_block,
)
from src.medical.fhir.staging_operator_constants import (
    OPERATOR_ACTIONS,
    SITE_STATE_COMPATIBILITY_FAILURE,
    SITE_STATE_DELAYED_PROJECTION,
    SITE_STATE_GROWING_BACKLOG,
    SITE_STATE_HEALTHY,
    SITE_STATE_PAUSED_CONNECTOR,
)
from src.medical.fhir.staging_verified_checkpoint import preserve_last_verified_on_failure
from src.medical.flags import medx_api_enabled, medx_inference_enabled, medx_workflow_enabled
from src.medical.synthetic_case.constants import DEMO06_CASE_ID, HANDOFF_CONSUMERS, WORKFLOW_FINDING_ID
from src.medical.synthetic_case.service import SyntheticCaseService


def _parse_ts(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw.replace("Z", "+00:00")
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _source_freshness_seconds(state: Dict[str, Any]) -> Optional[float]:
    ts = _parse_ts(str(state.get("last_successful_sync_at") or ""))
    if ts is None:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds()


def _derive_site_state(
    *,
    operational_status: str,
    connector_on: bool,
    staging_queue_depth: int,
    handoff_pending: int,
    handoff_failed: int,
    blocked_consumer: Optional[str],
    compatibility_error: bool,
) -> str:
    if compatibility_error:
        return SITE_STATE_COMPATIBILITY_FAILURE
    if (not connector_on) or operational_status.lower() in {"paused", "disabled"}:
        return SITE_STATE_PAUSED_CONNECTOR
    if handoff_pending > 0 and blocked_consumer in {"persistence_delivery", "change_brief_compat"}:
        return SITE_STATE_DELAYED_PROJECTION
    if staging_queue_depth > 0 or handoff_pending > 3:
        return SITE_STATE_GROWING_BACKLOG
    if handoff_failed > 0:
        return SITE_STATE_GROWING_BACKLOG
    if handoff_pending > 0:
        return SITE_STATE_DELAYED_PROJECTION
    return SITE_STATE_HEALTHY


def _blocked_stage(
    *,
    connector_stage: str,
    blocked_consumer: Optional[str],
    handoff_pending: int,
    staging_queue_depth: int,
) -> str:
    if staging_queue_depth > 0 or connector_stage not in ("idle", ""):
        return "source_pull"
    if blocked_consumer:
        if blocked_consumer in ("persistence_delivery", "change_brief_compat"):
            return "downstream_projection"
        return "handoff_queue"
    if handoff_pending > 0:
        return "handoff_queue"
    return "idle"


def _available_actions(
    *,
    site_state: str,
    handoff_failed: int,
    handoff_pending: int,
    connector_on: bool,
) -> List[str]:
    actions: List[str] = []
    if site_state == SITE_STATE_PAUSED_CONNECTOR:
        actions.append("resume_sync")
    if handoff_pending > 0:
        actions.append("process_handoffs")
    if handoff_failed > 0:
        actions.append("requeue_failed_handoffs")
    if site_state in {SITE_STATE_GROWING_BACKLOG, SITE_STATE_DELAYED_PROJECTION}:
        actions.extend(["resume_sync", "process_handoffs"])
    if site_state == SITE_STATE_COMPATIBILITY_FAILURE:
        actions.extend(["forward_recovery", "pause_intake", "rollback_workflow"])
    if connector_on:
        actions.append("backup_stores")
    return sorted(set(actions))


def build_operator_site_snapshot(
    checkpoint: MedxFhirStagingCheckpointStore,
    *,
    case_service: Optional[SyntheticCaseService] = None,
) -> Dict[str, Any]:
    cfg = load_fhir_staging_local_config()
    pilot = staging_profile_block()
    site_id = str(pilot.get("site_id") or "site-synthetic-hospital-01")
    state = checkpoint.get_connector_state()
    pending_staging = checkpoint.list_pending()
    failed_batches = checkpoint.list_failed_batches()
    svc = case_service or SyntheticCaseService()
    handoff = svc._handoff
    agg = handoff.aggregate_counts()
    blocked_consumer, blocked_err = handoff.blocked_consumer()
    handoff_pending = int(agg.get("pending", 0))
    handoff_failed = int(agg.get("failed", 0))
    error_codes = [str(r.get("error_code") or "")[:120] for r in failed_batches]
    error_codes.extend(str(r.get("error_code") or "") for r in handoff.list_failed_deliveries(limit=5))
    compatibility_error = any(
        code in {"invalid_source_mapping", "schema_mismatch", "compatibility_data_version", "trusted_source_mismatch"}
        for code in error_codes
    )
    operational = str(cfg.get("operational_status") or "unknown")
    connector_on = connector_enabled()
    site_state = _derive_site_state(
        operational_status=operational,
        connector_on=connector_on,
        staging_queue_depth=len(pending_staging),
        handoff_pending=handoff_pending,
        handoff_failed=handoff_failed,
        blocked_consumer=blocked_consumer,
        compatibility_error=compatibility_error,
    )
    connector_stage = str(state.get("processing_stage") or "idle")
    blocked_stage = _blocked_stage(
        connector_stage=connector_stage,
        blocked_consumer=blocked_consumer,
        handoff_pending=handoff_pending,
        staging_queue_depth=len(pending_staging),
    )
    queue_age = checkpoint.list_pending()
    staging_oldest: Optional[float] = None
    if queue_age:
        now = datetime.now(timezone.utc)
        ages: List[float] = []
        for row in queue_age:
            ts = _parse_ts(str(row.get("enqueued_at") or ""))
            if ts:
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                ages.append((now - ts).total_seconds())
        if ages:
            staging_oldest = max(ages)
    measurements = {
        "source_freshness_seconds": _source_freshness_seconds(state),
        "staging_queue_age_seconds": staging_oldest,
        "handoff_queue_age_seconds": handoff.oldest_pending_age_seconds(),
        "failed_deliveries": handoff_failed,
        "staging_failed_pages": len(failed_batches),
        "downstream_projection_lag_jobs": handoff_pending,
        "time_to_recover_seconds": None,
        "aggregate_handoff": agg,
    }
    try:
        mapped = handoff.resolve_identifier(
            case_id=DEMO06_CASE_ID,
            logical_role="finding_legacy_seed",
            store_name="workflow_findings_mapped",
        )
        completed_wf = handoff.connection().execute(
            """
            SELECT 1 FROM synthetic_case_handoff
            WHERE case_id=? AND consumer='workflow_finding' AND state='completed' LIMIT 1;
            """,
            (DEMO06_CASE_ID,),
        ).fetchone()
        finding_accessible = mapped is not None or completed_wf is not None
    except Exception:
        finding_accessible = False

    actions = _available_actions(
        site_state=site_state,
        handoff_failed=handoff_failed,
        handoff_pending=handoff_pending,
        connector_on=connector_on,
    )
    action_detail = {k: OPERATOR_ACTIONS[k] for k in actions if k in OPERATOR_ACTIONS}
    op_paths = resolve_operator_paths()
    return {
        "site_id": site_id,
        "synthetic_tenant_id": str(pilot.get("synthetic_tenant_id") or ""),
        "profile_id": str(cfg.get("profile_id") or ""),
        "operational_status": operational,
        "site_observable_state": site_state,
        "blocked_processing_stage": blocked_stage,
        "blocked_consumer": blocked_consumer,
        "blocked_error_code": (blocked_err or (error_codes[0] if error_codes else None)),
        "available_actions": actions,
        "action_endpoints": action_detail,
        "per_site_measurements": measurements,
        "connector": {
            "enabled": connector_on,
            "processing_stage": connector_stage,
            "last_cursor": state.get("last_cursor"),
            "last_successful_sync_at": state.get("last_successful_sync_at"),
            "queue_depth": len(pending_staging),
            "failed_batches": failed_batches,
        },
        "handoff_pipeline_order": list(HANDOFF_CONSUMERS),
        "feature_flags": {
            "medx_api_enabled": medx_api_enabled(),
            "medx_workflow_enabled": medx_workflow_enabled(),
            "medx_inference_enabled": medx_inference_enabled(),
        },
        "compatibility_data_version": str(operator_rehearsal_block().get("compatibility_data_version") or ""),
        "last_verified_checkpoint": preserve_last_verified_on_failure(),
        "workflow_finding_id": WORKFLOW_FINDING_ID,
        "reviews_recorded_available": finding_accessible,
        "operator_paths": {k: v for k, v in op_paths.items() if k != "site_id"},
    }