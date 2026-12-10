"""SQLite persistence for summary export drafts, approvals, and deliveries."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional, Tuple

from src.medical.follow_up_export.models import (
    ApplyOutcome,
    DeliveryState,
    DraftState,
    FollowUpSummaryDraft,
    SourceBinding,
    SummaryDeliveryRecord,
    SummaryExportApproval,
    TransportOutcome,
)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


def _binding_from_dict(data: Optional[Dict[str, Any]]) -> Optional[SourceBinding]:
    if not data:
        return None
    return SourceBinding(
        obligation_revision=int(data["obligation_revision"]),
        finding_revision=int(data["finding_revision"]),
        workflow_finding_revision_id=data.get("workflow_finding_revision_id"),
        case_checkpoint_id=str(data["case_checkpoint_id"]),
        case_txn_serial=int(data["case_txn_serial"]),
        source_versions_digest=str(data["source_versions_digest"]),
    )


def _draft_from_row(body: Dict[str, Any]) -> FollowUpSummaryDraft:
    binding = _binding_from_dict(body.get("source_binding"))
    return FollowUpSummaryDraft(
        draft_id=str(body["draft_id"]),
        draft_version=int(body["draft_version"]),
        tenant_id=str(body["tenant_id"]),
        case_id=str(body["case_id"]),
        patient_id=str(body["patient_id"]),
        obligation_id=str(body["obligation_id"]),
        finding_id=str(body["finding_id"]),
        finding_kind=str(body.get("finding_kind") or "follow_up_finding"),
        destination_id=str(body["destination_id"]),
        state=DraftState(str(body["state"])),
        created_at=str(body["created_at"]),
        created_by=str(body["created_by"]),
        updated_at=str(body["updated_at"]),
        workbench_case_id=str(body["workbench_case_id"]),
        case_checkpoint_id=str(body["case_checkpoint_id"]),
        case_checkpoint_label=str(body["case_checkpoint_label"]),
        accountable_owner_id=str(body["accountable_owner_id"]),
        follow_up_status=str(body["follow_up_status"]),
        reviewed_at=str(body["reviewed_at"]),
        review_decision=str(body["review_decision"]),
        reviewed_finding_summary=str(body["reviewed_finding_summary"]),
        unresolved_questions=list(body.get("unresolved_questions") or []),
        source_versions=list(body.get("source_versions") or []),
        source_binding=binding,
        receiver_preview_digest=str(body.get("receiver_preview_digest") or ""),
        invalidation_reason=body.get("invalidation_reason"),
    )


class FollowUpExportRepository:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._lock = Lock()
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS medx_summary_export_draft (
                    draft_id TEXT NOT NULL,
                    draft_version INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY (draft_id, draft_version)
                );
                CREATE TABLE IF NOT EXISTS medx_summary_export_approval (
                    approval_id TEXT PRIMARY KEY,
                    draft_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_summary_export_delivery (
                    delivery_id TEXT PRIMARY KEY,
                    client_request_id TEXT NOT NULL UNIQUE,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_summary_export_idempotency (
                    scope_key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    response TEXT NOT NULL
                );
                """
            )
            self.conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    @staticmethod
    def payload_hash(payload: Dict[str, Any]) -> str:
        return hashlib.sha256(_dumps(payload).encode()).hexdigest()

    def save_draft(self, draft: FollowUpSummaryDraft) -> None:
        with self.transaction():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO medx_summary_export_draft (draft_id, draft_version, body)
                VALUES (?, ?, ?);
                """,
                (draft.draft_id, draft.draft_version, _dumps(draft.to_dict())),
            )

    def get_draft(self, draft_id: str, *, version: Optional[int] = None) -> FollowUpSummaryDraft:
        if version is not None:
            row = self.conn.execute(
                "SELECT body FROM medx_summary_export_draft WHERE draft_id=? AND draft_version=?;",
                (draft_id, version),
            ).fetchone()
        else:
            row = self.conn.execute(
                """
                SELECT body FROM medx_summary_export_draft
                WHERE draft_id=? ORDER BY draft_version DESC LIMIT 1;
                """,
                (draft_id,),
            ).fetchone()
        if not row:
            raise KeyError(draft_id)
        return _draft_from_row(_loads(row["body"]))

    def list_draft_versions(self, draft_id: str) -> List[int]:
        rows = self.conn.execute(
            "SELECT draft_version FROM medx_summary_export_draft WHERE draft_id=? ORDER BY draft_version;",
            (draft_id,),
        ).fetchall()
        return [int(r["draft_version"]) for r in rows]

    def save_approval(self, approval: SummaryExportApproval) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO medx_summary_export_approval (approval_id, draft_id, body) VALUES (?,?,?);",
                (approval.approval_id, approval.draft_id, _dumps(approval.to_dict())),
            )

    def get_approval(self, approval_id: str) -> SummaryExportApproval:
        row = self.conn.execute(
            "SELECT body FROM medx_summary_export_approval WHERE approval_id=?;",
            (approval_id,),
        ).fetchone()
        if not row:
            raise KeyError(approval_id)
        data = _loads(row["body"])
        return SummaryExportApproval(
            approval_id=str(data["approval_id"]),
            draft_id=str(data["draft_id"]),
            draft_version=int(data["draft_version"]),
            destination_id=str(data["destination_id"]),
            case_checkpoint_id=str(data["case_checkpoint_id"]),
            case_id=str(data["case_id"]),
            actor_id=str(data["actor_id"]),
            approved_at=str(data["approved_at"]),
            source_binding=_binding_from_dict(data["source_binding"]) or SourceBinding(
                obligation_revision=0,
                finding_revision=0,
                workflow_finding_revision_id=None,
                case_checkpoint_id="",
                case_txn_serial=0,
                source_versions_digest="",
            ),
            invalidated=bool(data.get("invalidated")),
            invalidation_reason=data.get("invalidation_reason"),
        )

    def latest_approval_for_draft(self, draft_id: str) -> Optional[SummaryExportApproval]:
        row = self.conn.execute(
            """
            SELECT body FROM medx_summary_export_approval
            WHERE draft_id=? ORDER BY approved_at DESC LIMIT 1;
            """,
            (draft_id,),
        ).fetchone()
        if not row:
            return None
        data = _loads(row["body"])
        return self.get_approval(str(data["approval_id"]))

    def invalidate_approval(self, approval_id: str, *, reason: str) -> SummaryExportApproval:
        approval = self.get_approval(approval_id)
        approval.invalidated = True
        approval.invalidation_reason = reason
        self.save_approval(approval)
        return approval

    def save_delivery(self, record: SummaryDeliveryRecord) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO medx_summary_export_delivery (delivery_id, client_request_id, body) VALUES (?,?,?);",
                (record.delivery_id, record.client_request_id, _dumps(record.to_dict())),
            )

    def get_delivery(self, delivery_id: str) -> SummaryDeliveryRecord:
        row = self.conn.execute(
            "SELECT body FROM medx_summary_export_delivery WHERE delivery_id=?;",
            (delivery_id,),
        ).fetchone()
        if not row:
            raise KeyError(delivery_id)
        return _delivery_from_dict(_loads(row["body"]))

    def get_delivery_by_client_request(self, client_request_id: str) -> Optional[SummaryDeliveryRecord]:
        row = self.conn.execute(
            "SELECT body FROM medx_summary_export_delivery WHERE client_request_id=?;",
            (client_request_id,),
        ).fetchone()
        if not row:
            return None
        return _delivery_from_dict(_loads(row["body"]))


def _delivery_from_dict(data: Dict[str, Any]) -> SummaryDeliveryRecord:
    return SummaryDeliveryRecord(
        delivery_id=str(data["delivery_id"]),
        client_request_id=str(data["client_request_id"]),
        draft_id=str(data["draft_id"]),
        draft_version=int(data["draft_version"]),
        approval_id=str(data["approval_id"]),
        destination_id=str(data["destination_id"]),
        tenant_id=str(data["tenant_id"]),
        state=DeliveryState(str(data["state"])),
        transport_outcome=TransportOutcome(str(data["transport_outcome"])),
        apply_outcome=ApplyOutcome(str(data["apply_outcome"])),
        receiver_message_id=data.get("receiver_message_id"),
        created_at=str(data["created_at"]),
        updated_at=str(data["updated_at"]),
        payload_digest=str(data["payload_digest"]),
        receiver_ack=data.get("receiver_ack"),
        apply_ack=data.get("apply_ack"),
        detail=dict(data.get("detail") or {}),
    )