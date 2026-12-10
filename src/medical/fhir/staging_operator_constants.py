"""Bounded site states and error codes for MEDX hospital staging operator drills."""

from __future__ import annotations

from typing import Dict, FrozenSet, Tuple

# Operator-visible site states (synthetic hospital rehearsal).
SITE_STATE_HEALTHY = "healthy_site"
SITE_STATE_PAUSED_CONNECTOR = "paused_connector"
SITE_STATE_GROWING_BACKLOG = "growing_backlog"
SITE_STATE_DELAYED_PROJECTION = "delayed_projection"
SITE_STATE_COMPATIBILITY_FAILURE = "compatibility_failure"

SITE_STATES: FrozenSet[str] = frozenset(
    {
        SITE_STATE_HEALTHY,
        SITE_STATE_PAUSED_CONNECTOR,
        SITE_STATE_GROWING_BACKLOG,
        SITE_STATE_DELAYED_PROJECTION,
        SITE_STATE_COMPATIBILITY_FAILURE,
    }
)

# Bounded error codes surfaced in status (no free-text PHI).
BOUNDED_ERROR_CODES: FrozenSet[str] = frozenset(
    {
        "authorization_rejected",
        "compatibility_data_version",
        "connector_disabled",
        "delivery_failed",
        "duplicate_delivery",
        "fixture_credentials_expired",
        "intake_rejected",
        "intake_transaction_failed",
        "invalid_cursor",
        "invalid_source_mapping",
        "network_error",
        "patient_not_granted",
        "schema_mismatch",
        "simulated_interrupted_consumer",
        "simulated_page_failure",
        "source_unavailable",
        "trusted_source_mismatch",
        "unknown_consumer",
    }
)

PROCESSING_STAGES: Tuple[str, ...] = (
    "source_pull",
    "fhir_intake",
    "handoff_queue",
    "downstream_projection",
    "idle",
)

OPERATOR_ACTIONS: Dict[str, str] = {
    "resume_sync": "POST /api/medx/fhir/staging/sync?resume=true",
    "process_handoffs": "POST /api/medx/fhir/staging/operator/process-handoffs",
    "requeue_failed_handoffs": "POST /api/medx/fhir/staging/operator/requeue-handoffs",
    "backup_stores": "POST /api/medx/fhir/staging/operator/backup",
    "restore_stores": "POST /api/medx/fhir/staging/operator/restore",
    "pause_intake": "Set operational_status=paused in medx_fhir_staging_local.yaml or env override",
    "forward_recovery": "Run persistence migration (MedxPersistenceStore reopen) then resume_sync",
    "rollback_workflow": "Set S3M_MEDX_WORKFLOW_ENABLED=false to pause downstream task creation",
}