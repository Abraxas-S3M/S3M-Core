"""SQLite persistence for care-episode referrals and operational events."""

from __future__ import annotations

import json
import os
import sqlite3
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from src.medical.care_episode.referral.models import ReferralEvent, ReferralOperationalEvent, ReferralRecord, ReferralState


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


def _record_from_row(body: Dict[str, Any]) -> ReferralRecord:
    return ReferralRecord(
        referral_id=str(body["referral_id"]),
        episode_id=str(body["episode_id"]),
        tenant_id=str(body["tenant_id"]),
        patient_id=str(body["patient_id"]),
        obligation_id=str(body["obligation_id"]),
        finding_id=str(body["finding_id"]),
        case_id=str(body["case_id"]),
        case_checkpoint_id=str(body["case_checkpoint_id"]),
        sending_team_id=str(body["sending_team_id"]),
        sending_owner_id=str(body["sending_owner_id"]),
        receiving_team_id=str(body["receiving_team_id"]),
        receiving_owner_id=str(body["receiving_owner_id"]),
        destination_id=str(body["destination_id"]),
        state=ReferralState(str(body["state"])),
        revision=int(body["revision"]),
        summary_stale=bool(body.get("summary_stale")),
        export_draft_id=str(body["export_draft_id"]),
        export_draft_version=int(body["export_draft_version"]),
        export_approval_id=body.get("export_approval_id"),
        delivery_id=body.get("delivery_id"),
        delivery_acknowledged=bool(body.get("delivery_acknowledged")),
        evidence_summary_digest=str(body["evidence_summary_digest"]),
        accepted_handoff_digest=body.get("accepted_handoff_digest"),
        accountable_team_id=str(body["accountable_team_id"]),
        accountable_owner_id=str(body["accountable_owner_id"]),
        created_at=str(body["created_at"]),
        updated_at=str(body["updated_at"]),
        linked_impact_ids=list(body.get("linked_impact_ids") or []),
    )


class CareEpisodeReferralRepository:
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
                CREATE TABLE IF NOT EXISTS medx_care_episode_referral (
                    referral_id TEXT PRIMARY KEY,
                    body TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_care_episode_referral_event (
                    event_id TEXT PRIMARY KEY,
                    referral_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_care_episode_referral_idempotency (
                    scope TEXT PRIMARY KEY,
                    request_digest TEXT NOT NULL,
                    response TEXT NOT NULL
                );
                """
            )
            self.conn.commit()

    def save_referral(self, record: ReferralRecord) -> None:
        body = record.to_dict()
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO medx_care_episode_referral (referral_id, body, updated_at)
                VALUES (?,?,?)
                ON CONFLICT(referral_id) DO UPDATE SET body=excluded.body, updated_at=excluded.updated_at;
                """,
                (record.referral_id, _dumps(body), record.updated_at),
            )
            self.conn.commit()

    def get_referral(self, referral_id: str) -> ReferralRecord:
        row = self.conn.execute(
            "SELECT body FROM medx_care_episode_referral WHERE referral_id=?;",
            (referral_id,),
        ).fetchone()
        if row is None:
            raise KeyError(referral_id)
        return _record_from_row(_loads(row["body"]))

    def append_event(self, event: ReferralEvent) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO medx_care_episode_referral_event (event_id, referral_id, body, occurred_at)
                VALUES (?,?,?,?);
                """,
                (event.event_id, event.referral_id, _dumps(event.to_dict()), event.occurred_at),
            )
            self.conn.commit()

    def list_events(self, referral_id: str) -> List[ReferralEvent]:
        rows = self.conn.execute(
            """
            SELECT body FROM medx_care_episode_referral_event
            WHERE referral_id=? ORDER BY occurred_at ASC, event_id ASC;
            """,
            (referral_id,),
        ).fetchall()
        out: List[ReferralEvent] = []
        for row in rows:
            body = _loads(row["body"])
            out.append(
                ReferralEvent(
                    event_id=str(body["event_id"]),
                    referral_id=str(body["referral_id"]),
                    event_type=ReferralOperationalEvent(str(body["event_type"])),
                    actor_id=str(body["actor_id"]),
                    occurred_at=str(body["occurred_at"]),
                    accountable_team_id=str(body["accountable_team_id"]),
                    accountable_owner_id=str(body["accountable_owner_id"]),
                    evidence_summary_digest=str(body["evidence_summary_digest"]),
                    detail=dict(body.get("detail") or {}),
                )
            )
        return out

    def idempotency_check(self, scope: str, request_digest: str) -> Tuple[str, Optional[Dict[str, Any]]]:
        row = self.conn.execute(
            "SELECT request_digest, response FROM medx_care_episode_referral_idempotency WHERE scope=?;",
            (scope,),
        ).fetchone()
        if row is None:
            return "new", None
        if str(row["request_digest"]) != request_digest:
            return "conflict", None
        return "replay", _loads(row["response"])

    def idempotency_store(self, scope: str, request_digest: str, response: Dict[str, Any]) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO medx_care_episode_referral_idempotency (scope, request_digest, response)
                VALUES (?,?,?)
                ON CONFLICT(scope) DO UPDATE SET request_digest=excluded.request_digest, response=excluded.response;
                """,
                (scope, request_digest, _dumps(response)),
            )
            self.conn.commit()

    def new_event_id(self) -> str:
        return f"ref-evt-{uuid4().hex[:12]}"