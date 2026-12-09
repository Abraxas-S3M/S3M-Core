"""Patient Change Brief service — accepted revisions, citation impacts, reviewer brief."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any, Optional
from uuid import uuid4

from src.medical.workflow.comparator import (
    ComparisonKind,
    FieldComparison,
    SourceLifecycle,
    compare_cited_field,
)
from src.medical.workflow.models import (
    AmendmentProcessingState,
    EvidenceRole,
    ImpactReasonCode,
)
from src.medical.workflow.store import MedxWorkflowStore, stable_impact_id


def _default_db_path() -> str:
    return os.environ.get("MEDX_WORKFLOW_DB_PATH", "data/medical/medx_change_brief.db")


def _reason_for_comparison(role: str, comparison: FieldComparison) -> Optional[ImpactReasonCode]:
    if comparison.lifecycle_invalidation:
        return ImpactReasonCode.SOURCE_INVALIDATED
    if comparison.kind in (ComparisonKind.UNCHANGED, ComparisonKind.FORMATTING_ONLY):
        return None
    if comparison.kind == ComparisonKind.UNRESOLVED_MAPPING:
        return ImpactReasonCode.EVIDENCE_UNRESOLVED
    if comparison.kind == ComparisonKind.REMOVED_OR_WITHDRAWN:
        return ImpactReasonCode.CITED_PASSAGE_REMOVED
    if comparison.kind == ComparisonKind.SUBSTANTIVE:
        if role == EvidenceRole.SUPPORTING.value:
            return ImpactReasonCode.SUPPORTING_EVIDENCE_CHANGED
        return ImpactReasonCode.CONTRADICTING_EVIDENCE_CHANGED
    return None


class MedxChangeBriefService:
    """Comparator-backed impacts and paginated patient change brief."""

    def __init__(self, store: Optional[MedxWorkflowStore] = None) -> None:
        self._store = store or MedxWorkflowStore(_default_db_path())

    @property
    def store(self) -> MedxWorkflowStore:
        return self._store

    def accept_source_revision(
        self,
        *,
        patient_id: str,
        source_id: str,
        fields: dict[str, str],
        lifecycle: SourceLifecycle = SourceLifecycle.ACTIVE,
        predecessor_revision_id: Optional[str] = None,
        amendment_id: Optional[str] = None,
        defer_impacts: bool = False,
    ) -> dict[str, Any]:
        amendment_id = amendment_id or str(uuid4())
        revision_id = str(uuid4())

        if predecessor_revision_id is None:
            latest = self._store.get_latest_source_revision(patient_id, source_id)
            if latest is not None:
                predecessor_revision_id = latest["revision_id"]
                revision_number = int(latest["revision_number"]) + 1
            else:
                revision_number = 1
        else:
            pred = self._store.get_source_revision(predecessor_revision_id)
            if pred is None:
                raise ValueError("predecessor_revision_not_found")
            revision_number = int(pred["revision_number"]) + 1

        impacts_payload: list[dict[str, Any]] = []
        processing_state = (
            AmendmentProcessingState.IMPACTS_PENDING if defer_impacts else AmendmentProcessingState.COMPLETE
        )
        event_id = str(uuid4())
        committed_at: Optional[str] = None

        with self._store.transaction() as conn:
            committed_at = self._store.insert_source_revision(
                conn,
                revision_id=revision_id,
                patient_id=patient_id,
                source_id=source_id,
                revision_number=revision_number,
                fields=fields,
                lifecycle=lifecycle,
                predecessor_revision_id=predecessor_revision_id,
                amendment_id=amendment_id,
            )
            if defer_impacts:
                self._store.enqueue_pending_impact_job(conn, amendment_id=amendment_id, patient_id=patient_id)
            self._store.record_committed_event(
                conn,
                event_id=event_id,
                patient_id=patient_id,
                amendment_id=amendment_id,
                source_id=source_id,
                new_revision_id=revision_id,
                processing_state=processing_state,
                payload={
                    "amendment_id": amendment_id,
                    "source_id": source_id,
                    "revision_id": revision_id,
                    "revision_number": revision_number,
                    "impacts": impacts_payload,
                    "lifecycle": lifecycle.value,
                },
            )

        if not defer_impacts:
            try:
                with self._store.transaction() as conn:
                    impacts_payload = self._materialize_impacts(
                        conn,
                        patient_id=patient_id,
                        source_id=source_id,
                        amendment_id=amendment_id,
                        predecessor_revision_id=predecessor_revision_id,
                        new_revision_id=revision_id,
                        new_fields=fields,
                        new_lifecycle=lifecycle,
                    )
                    payload = {
                        "amendment_id": amendment_id,
                        "source_id": source_id,
                        "revision_id": revision_id,
                        "revision_number": revision_number,
                        "impacts": impacts_payload,
                        "lifecycle": lifecycle.value,
                    }
                    conn.execute(
                        """
                        UPDATE committed_events
                        SET payload_json = ?, processing_state = ?
                        WHERE amendment_id = ?
                        """,
                        (
                            json.dumps(payload, ensure_ascii=True, sort_keys=True),
                            AmendmentProcessingState.COMPLETE.value,
                            amendment_id,
                        ),
                    )
                processing_state = AmendmentProcessingState.COMPLETE
            except Exception:
                with self._store.transaction() as conn:
                    self._store.enqueue_pending_impact_job(conn, amendment_id=amendment_id, patient_id=patient_id)
                processing_state = AmendmentProcessingState.IMPACTS_PENDING

        return {
            "amendment_id": amendment_id,
            "revision_id": revision_id,
            "revision_number": revision_number,
            "committed_at": committed_at,
            "processing_state": processing_state.value,
            "impact_count": len(impacts_payload),
            "event_id": event_id,
        }

    def process_pending_impact_job(self, amendment_id: str) -> dict[str, Any]:
        event = self._store.get_event_by_amendment(amendment_id)
        if event is None:
            raise ValueError("amendment_event_not_found")

        revision = self._store.get_source_revision(event["new_revision_id"])
        if revision is None:
            raise ValueError("revision_not_found")

        pred_id = revision.get("predecessor_revision_id")
        fields = json.loads(revision["fields_json"])
        lifecycle = SourceLifecycle(revision["lifecycle"])

        try:
            with self._store.transaction() as conn:
                impacts_payload = self._materialize_impacts(
                    conn,
                    patient_id=revision["patient_id"],
                    source_id=revision["source_id"],
                    amendment_id=amendment_id,
                    predecessor_revision_id=pred_id,
                    new_revision_id=revision["revision_id"],
                    new_fields=fields,
                    new_lifecycle=lifecycle,
                )
                payload = json.loads(event["payload_json"])
                payload["impacts"] = impacts_payload
                conn.execute(
                    "UPDATE committed_events SET payload_json = ?, processing_state = ? WHERE amendment_id = ?",
                    (
                        json.dumps(payload, ensure_ascii=True, sort_keys=True),
                        AmendmentProcessingState.COMPLETE.value,
                        amendment_id,
                    ),
                )
            self._store.delete_pending_job(amendment_id)
        except Exception as exc:
            self._store.bump_pending_attempt(amendment_id, str(exc))
            raise
        return {"amendment_id": amendment_id, "impact_count": len(impacts_payload), "processing_state": "complete"}

    def _materialize_impacts(
        self,
        conn,
        *,
        patient_id: str,
        source_id: str,
        amendment_id: str,
        predecessor_revision_id: Optional[str],
        new_revision_id: str,
        new_fields: dict[str, str],
        new_lifecycle: SourceLifecycle,
    ) -> list[dict[str, Any]]:
        if predecessor_revision_id is None:
            return []

        pred_row = self._store.get_source_revision(predecessor_revision_id)
        if pred_row is None:
            return []

        pred_fields = json.loads(pred_row["fields_json"])
        pred_lifecycle = SourceLifecycle(pred_row["lifecycle"])
        edges = self._store.list_edges_for_source(patient_id, source_id)
        impacts: list[dict[str, Any]] = []

        for edge in edges:
            comparison = compare_cited_field(
                predecessor_fields=pred_fields,
                successor_fields=new_fields,
                field_path=edge["field_path"],
                span_anchor=edge["span_anchor"],
                predecessor_lifecycle=pred_lifecycle,
                successor_lifecycle=new_lifecycle,
            )
            reason = _reason_for_comparison(edge["evidence_role"], comparison)
            if reason is None:
                continue

            finding_revision_id = edge["finding_revision_id"]
            impact_id = self._store.upsert_review_impact(
                conn,
                amendment_id=amendment_id,
                patient_id=patient_id,
                finding_revision_id=finding_revision_id,
                edge_id=edge["edge_id"],
                reason_code=reason,
                old_source_revision_id=predecessor_revision_id,
                new_source_revision_id=new_revision_id,
                comparison=comparison.to_dict(),
            )
            finding_rev = self._store.get_finding_revision(finding_revision_id)
            decision = self._store.get_decision_for_revision(finding_revision_id)
            impacts.append(
                {
                    "impact_id": impact_id or stable_impact_id(amendment_id, finding_revision_id, edge["edge_id"]),
                    "finding_revision_id": finding_revision_id,
                    "finding_summary": finding_rev["summary"] if finding_rev else None,
                    "finding_review_state": "pending_review" if finding_rev else None,
                    "original_decision": {
                        "clinician_id": decision["clinician_id"],
                        "rationale": decision["rationale"],
                        "decided_at": decision["decided_at"],
                    }
                    if decision
                    else None,
                    "reason_code": reason.value,
                    "evidence_role": edge["evidence_role"],
                    "field_path": edge["field_path"],
                    "restricted": bool(edge["restricted"]),
                    "before_passage": comparison.before_passage if not edge["restricted"] else None,
                    "after_passage": comparison.after_passage if not edge["restricted"] else None,
                    "comparison_kind": comparison.kind.value,
                }
            )
        return impacts

    def patient_change_brief(
        self,
        *,
        patient_id: str,
        reviewer_id: Optional[str] = None,
        after_event_seq: int = 0,
        limit: int = 20,
        include_restricted: bool = False,
    ) -> dict[str, Any]:
        events, next_cursor = self._store.list_events(
            patient_id,
            after_seq=after_event_seq,
            limit=limit,
            include_restricted=include_restricted,
        )
        grouped: list[dict[str, Any]] = []
        all_impact_ids: list[str] = []

        for event in events:
            payload = event["payload"]
            impacts = payload.get("impacts") or []
            for imp in impacts:
                all_impact_ids.append(str(imp.get("impact_id")))
            grouped.append(
                {
                    "event_seq": event["event_seq"],
                    "event_id": event["event_id"],
                    "amendment_id": event["amendment_id"],
                    "source_id": event["source_id"],
                    "new_revision_id": event["new_revision_id"],
                    "processing_state": event["processing_state"],
                    "committed_at": event["committed_at"],
                    "lifecycle": payload.get("lifecycle"),
                    "impacts": impacts,
                    "impact_count_visible": payload.get("impact_count_visible", len(impacts)),
                    "impact_count_total": payload.get("impact_count_total", len(impacts)),
                }
            )

        tasks = self._store.list_tasks_for_impacts(all_impact_ids)
        for group in grouped:
            for imp in group["impacts"]:
                imp_id = str(imp.get("impact_id"))
                imp["follow_up_tasks"] = tasks.get(imp_id, [])

        checkpoint = None
        unread_count = None
        if reviewer_id:
            checkpoint = self._store.get_read_checkpoint(reviewer_id, patient_id)
            unread_count = self._store.count_unread_events(
                patient_id, reviewer_id, include_restricted=include_restricted
            )

        return {
            "patient_id": patient_id,
            "route": "/api/medx/workflow/patients/{patient_id}/changes",
            "groups": grouped,
            "pagination": {
                "after_event_seq": after_event_seq,
                "next_event_seq": next_cursor,
                "limit": limit,
            },
            "read_checkpoint": checkpoint,
            "unread_event_count": unread_count,
            "disclaimer": "Brief viewing does not constitute finding review or clinical acceptance.",
        }

    def mark_brief_read(self, *, patient_id: str, reviewer_id: str, event_seq: int) -> dict[str, Any]:
        return self._store.set_read_checkpoint(reviewer_id, patient_id, event_seq)


@lru_cache(maxsize=1)
def get_medx_change_brief_service() -> MedxChangeBriefService:
    return MedxChangeBriefService()