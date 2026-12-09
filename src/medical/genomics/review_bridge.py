"""Bridge genetics review items into MEDX follow-up tasks and clinician audit trail."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

import sqlite3

from src.medical.genomics.comparison_engine import WatchComparisonResult
from src.medical.genomics.comparison_policy import GenomicsComparisonPolicy


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class GenomicsReviewBridge:
    """Creates accountable follow-up work without automating clinical decisions."""

    def __init__(self, policy: GenomicsComparisonPolicy) -> None:
        self._policy = policy

    def obligation_key(self, *, patient_id: str, lab_finding_id: str, outcome_kind: str) -> str:
        return f"{self._policy.obligation_prefix}:{patient_id}:{lab_finding_id}:{outcome_kind}"

    def create_follow_up_task(
        self,
        conn: sqlite3.Connection,
        *,
        task_id: str,
        patient_id: str,
        obligation_key: str,
        owner_actor_id: str,
        reopen_reason: str,
    ) -> None:
        due = _utc_iso(datetime.now(timezone.utc) + timedelta(days=14))
        conn.execute(
            """
            INSERT INTO medx_follow_up_task
            (task_id, patient_id, obligation_key, status, owner_actor_id, due_at, reopen_reason,
             closure_requirements_json, acknowledged_at, acknowledged_by, closed_at,
             closing_record_id, closing_review_id, prior_review_id)
            VALUES (?, ?, ?, 'open', ?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, NULL)
            ON CONFLICT(patient_id, obligation_key) DO UPDATE SET
              status = CASE WHEN medx_follow_up_task.status = 'closed' THEN 'open' ELSE medx_follow_up_task.status END,
              reopen_reason = excluded.reopen_reason,
              owner_actor_id = excluded.owner_actor_id
            """,
            (
                task_id,
                patient_id,
                obligation_key,
                owner_actor_id,
                due,
                reopen_reason,
                json.dumps(["genetics_reinterpretation_review", "documented_clinical_interpretation"]),
            ),
        )
        conn.execute(
            """
            INSERT INTO medx_task_event
            (event_id, task_id, event_type, actor_id, at_time, payload_json)
            VALUES (?, ?, 'opened', 'genomics-watch', ?, ?)
            """,
            (
                f"tev-{uuid4().hex[:12]}",
                task_id,
                _utc_iso(),
                json.dumps({"synthetic": True, "source": "genomic_reinterpretation_watch"}),
            ),
        )

    def materialize_review_item(
        self,
        conn: sqlite3.Connection,
        *,
        comparison: WatchComparisonResult,
        receipt_id: str,
        lab_report_record_id: str,
        prior_review_id: Optional[str],
    ) -> Dict[str, Any]:
        if not comparison.patient_id or not comparison.lab_finding_id:
            raise ValueError("review items require resolved patient mapping")
        now = _utc_iso()
        obligation_key = self.obligation_key(
            patient_id=comparison.patient_id,
            lab_finding_id=comparison.lab_finding_id,
            outcome_kind=comparison.outcome_kind.value,
        )
        task_id = f"task-genomics-{uuid4().hex[:10]}"
        self.create_follow_up_task(
            conn,
            task_id=task_id,
            patient_id=comparison.patient_id,
            obligation_key=obligation_key,
            owner_actor_id=self._policy.follow_up_owner_actor_id,
            reopen_reason=comparison.what_changed,
        )
        payload = {
            "lab_classification": comparison.lab_classification,
            "new_assertion_classification": comparison.new_assertion_classification,
            "match_reason": comparison.match_reason,
            "what_changed": comparison.what_changed,
            "prior_evidence_version": comparison.prior_evidence_version,
            "current_evidence_version": comparison.current_evidence_version,
            "rule_id": comparison.rule_id,
            "automated_match": True,
            "clinical_decision_deferred_to_reviewer": True,
        }
        from src.medical.genomics import store as genomics_store

        review_item_id = genomics_store.insert_review_item(
            conn,
            {
                "patient_id": comparison.patient_id,
                "lab_finding_id": comparison.lab_finding_id,
                "outcome_kind": comparison.outcome_kind.value,
                "rule_id": comparison.rule_id,
                "receipt_id": receipt_id,
                "accountable_owner_id": self._policy.follow_up_owner_actor_id,
                "status": "open",
                "obligation_key": obligation_key,
                "follow_up_task_id": task_id,
                "lab_report_record_id": lab_report_record_id,
                "prior_review_id": prior_review_id,
                "payload": payload,
                "created_at": now,
                "updated_at": now,
            },
        )
        genomics_store.insert_audit(
            conn,
            {
                "review_item_id": review_item_id,
                "actor_id": "genomics-watch",
                "action": "created",
                "notes": "Automated reinterpretation match; clinical diagnosis and patient communication deferred.",
                "recorded_at": now,
            },
        )
        return {
            "review_item_id": review_item_id,
            "follow_up_task_id": task_id,
            "obligation_key": obligation_key,
        }


def apply_reviewer_action(
    conn: sqlite3.Connection,
    *,
    review_item_id: str,
    actor_id: str,
    action: str,
    notes: str = "",
    interpretation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    from src.medical.genomics import store as genomics_store

    item = genomics_store.fetch_review_item(conn, review_item_id)
    if item is None:
        raise KeyError("review item not found")
    now = _utc_iso()
    status = str(item["status"])
    if action == "acknowledge":
        status = "acknowledged"
    elif action == "defer":
        status = "deferred"
    elif action == "request_clarification":
        status = "clarification_requested"
    elif action == "record_interpretation":
        status = "reviewed"
    else:
        raise ValueError(f"unsupported genetics review action: {action}")

    conn.execute(
        "UPDATE medx_genomics_review_item SET status = ?, updated_at = ? WHERE review_item_id = ?",
        (status, now, review_item_id),
    )
    genomics_store.insert_audit(
        conn,
        {
            "review_item_id": review_item_id,
            "actor_id": actor_id,
            "action": action,
            "notes": notes,
            "interpretation_json": interpretation,
            "recorded_at": now,
        },
    )
    if item.get("follow_up_task_id") and action == "acknowledge":
        conn.execute(
            """
            UPDATE medx_follow_up_task
            SET acknowledged_at = ?, acknowledged_by = ?
            WHERE task_id = ?
            """,
            (now, actor_id, item["follow_up_task_id"]),
        )
    updated = genomics_store.fetch_review_item(conn, review_item_id)
    assert updated is not None
    return updated