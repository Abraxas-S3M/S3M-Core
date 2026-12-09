"""Synthetic persisted MEDX case for replay integration tests and demo API."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.case.events import MedxEventType
from src.medical.case.store import MedxCaseStore

CASE_ID = "synthetic-demo-case"
SAME_WALL_CLOCK = "2026-06-15T10:00:00+00:00"


def seed_replay_demo_case(store: MedxCaseStore) -> Dict[str, Any]:
    """Build full scenario: checkpoints, late obs, tied timestamps, reversal, amendment."""
    checkpoint_ids: Dict[str, str] = {}

    txn = store.commit_unit_of_work(
        CASE_ID,
        [
            (MedxEventType.CASE_OPENED, {"case_id": CASE_ID, "owner": "dr-alpha", "task_status": "open"}, None),
            (
                MedxEventType.RULE_VERSION_PINNED,
                {"rule_id": "timeline_transform", "version": "1.2.0"},
                None,
            ),
            (
                MedxEventType.EVIDENCE_REVISION,
                {
                    "evidence_id": "ev-hba1c",
                    "revision_id": "ev-hba1c-r1",
                    "passage": "HbA1c 8.1% (synthetic)",
                    "source_id": "src-lab",
                    "clinical_event_time": "2026-06-01T08:00:00+00:00",
                },
                "2026-06-01T08:00:00+00:00",
            ),
            (
                MedxEventType.EVIDENCE_VERSION_SELECTED,
                {"evidence_id": "ev-hba1c", "revision_id": "ev-hba1c-r1"},
                None,
            ),
            (
                MedxEventType.FINDING_REVISION,
                {
                    "finding_id": "find-glycemic",
                    "revision_id": "find-glycemic-r1",
                    "statement": "Suboptimal glycemic control (synthetic)",
                    "clinical_event_time": "2026-06-01T09:00:00+00:00",
                },
                "2026-06-01T09:00:00+00:00",
            ),
        ],
    )
    cp_pre = store.ensure_checkpoint(CASE_ID, txn.txn_serial, label="before_first_review")
    checkpoint_ids["before_first_review"] = cp_pre.checkpoint_id

    txn_review1 = store.commit_unit_of_work(
        CASE_ID,
        [
            (
                MedxEventType.CLINICIAN_REVIEW,
                {
                    "review_id": "rev-001",
                    "verdict": "acknowledged",
                    "completed_at": "2026-06-10T14:00:00+00:00",
                },
                "2026-06-10T14:00:00+00:00",
            ),
            (
                MedxEventType.IMPACT_EVENT,
                {
                    "impact_id": "imp-001",
                    "severity": "moderate",
                    "summary": "Follow-up labs obligated",
                    "affected_entity_type": "finding",
                    "affected_entity_id": "find-glycemic",
                    "caused_by_event_id": "pending",
                    "obligation_labels": ["repeat_hba1c"],
                },
                None,
            ),
        ],
    )
    cp_first = store.ensure_checkpoint(
        CASE_ID, txn_review1.txn_serial, label="after_first_review", review_id="rev-001"
    )
    checkpoint_ids["after_first_review"] = cp_first.checkpoint_id

    # Late observation: clinical time before first review, recorded after.
    store.commit_unit_of_work(
        CASE_ID,
        [
            (
                MedxEventType.OBSERVATION_RECORDED,
                {
                    "observation_id": "obs-retro-creat",
                    "label": "Creatinine 1.0 mg/dL (synthetic, late chart arrival)",
                    "clinical_event_time": "2026-06-05T07:00:00+00:00",
                },
                "2026-06-05T07:00:00+00:00",
            ),
        ],
    )

    # Two commits share wall-clock — tie_breaker + txn_serial disambiguate.
    store.commit_unit_of_work(
        CASE_ID,
        [
            (
                MedxEventType.RECONCILIATION_DECISION,
                {
                    "decision_id": "recon-meds",
                    "issue": "Medication list mismatch",
                    "resolution": "Prefer pharmacy feed",
                },
                None,
            ),
        ],
        recorded_at=SAME_WALL_CLOCK,
        tie_breaker=0,
    )
    store.commit_unit_of_work(
        CASE_ID,
        [
            (
                MedxEventType.EVIDENCE_REVISION,
                {
                    "evidence_id": "ev-radiology",
                    "revision_id": "ev-rad-r1",
                    "passage": "No acute process (synthetic report)",
                    "source_id": "src-radiology",
                    "clinical_event_time": "2026-06-14T11:00:00+00:00",
                },
                "2026-06-14T11:00:00+00:00",
            ),
            (
                MedxEventType.EVIDENCE_VERSION_SELECTED,
                {"evidence_id": "ev-radiology", "revision_id": "ev-rad-r1"},
                None,
            ),
        ],
        recorded_at=SAME_WALL_CLOCK,
        tie_breaker=1,
    )

    store.commit_unit_of_work(
        CASE_ID,
        [
            (
                MedxEventType.FINDING_REVISION,
                {
                    "finding_id": "find-glycemic",
                    "revision_id": "find-glycemic-r2",
                    "statement": "Glycemic control improved per amendment (synthetic)",
                    "clinical_event_time": "2026-06-16T09:00:00+00:00",
                    "amends_revision_id": "find-glycemic-r1",
                },
                "2026-06-16T09:00:00+00:00",
            ),
        ],
    )

    txn_owner = store.commit_unit_of_work(
        CASE_ID,
        [(MedxEventType.OWNERSHIP_TRANSFER, {"new_owner": "dr-beta"}, None)],
    )
    cp_transfer = store.ensure_checkpoint(
        CASE_ID, txn_owner.txn_serial, label="after_ownership_transfer"
    )
    checkpoint_ids["after_ownership_transfer"] = cp_transfer.checkpoint_id

    txn_close = store.commit_unit_of_work(
        CASE_ID,
        [
            (MedxEventType.TASK_TRANSITION, {"status": "closed"}, None),
            (
                MedxEventType.CLINICIAN_REVIEW,
                {
                    "review_id": "rev-close",
                    "verdict": "closed",
                    "completed_at": "2026-06-20T16:00:00+00:00",
                },
                "2026-06-20T16:00:00+00:00",
            ),
        ],
    )
    cp_closed = store.ensure_checkpoint(
        CASE_ID, txn_close.txn_serial, label="after_closure", review_id="rev-close"
    )
    checkpoint_ids["after_closure"] = cp_closed.checkpoint_id

    store.commit_unit_of_work(
        CASE_ID,
        [
            (MedxEventType.RECONCILIATION_REVERSAL, {"decision_id": "recon-meds"}, None),
        ],
    )
    txn_policy = store.commit_unit_of_work(
        CASE_ID,
        [
            (
                MedxEventType.WORKFLOW_POLICY_CHANGE,
                {"policy": {"require_second_review": True}},
                None,
            ),
        ],
    )
    cp_recon = store.ensure_checkpoint(
        CASE_ID, txn_policy.txn_serial, label="after_reconciliation_resolved"
    )
    checkpoint_ids["after_reconciliation_resolved"] = cp_recon.checkpoint_id

    return {
        "case_id": CASE_ID,
        "checkpoint_ids": checkpoint_ids,
        "synthetic_only": True,
    }