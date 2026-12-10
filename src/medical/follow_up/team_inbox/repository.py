"""Durable team inbox state — referrals, milestones, urgency, transitions."""

from __future__ import annotations

import json
import os
from threading import Lock
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.follow_up.team_inbox.models import (
    EscalationMilestone,
    ReferralStatus,
    TeamInboxTransition,
    TeamInboxTransitionKind,
    TeamReferral,
)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


class TeamInboxRepository:
    def __init__(self, db_path: str) -> None:
        import sqlite3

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
                CREATE TABLE IF NOT EXISTS team_inbox_meta (
                    obligation_id TEXT PRIMARY KEY,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS team_referrals (
                    referral_id TEXT PRIMARY KEY,
                    obligation_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_team_referrals_ob ON team_referrals(obligation_id);
                CREATE TABLE IF NOT EXISTS team_escalation_milestones (
                    dedupe_key TEXT PRIMARY KEY,
                    obligation_id TEXT NOT NULL,
                    body TEXT NOT NULL,
                    fire_at TEXT NOT NULL,
                    applied INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_team_escalation_fire ON team_escalation_milestones(fire_at);
                CREATE TABLE IF NOT EXISTS team_inbox_transitions (
                    transition_id TEXT PRIMARY KEY,
                    obligation_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_team_inbox_trans_ob ON team_inbox_transitions(obligation_id);
                CREATE TABLE IF NOT EXISTS team_inbox_idempotency (
                    scope_key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    response TEXT NOT NULL
                );
                """
            )
            self.conn.commit()

    def payload_hash(self, payload: Dict[str, Any]) -> str:
        import hashlib

        return hashlib.sha256(_dumps(payload).encode("utf-8")).hexdigest()

    def check_idempotency(self, scope_key: str, payload: Dict[str, Any]) -> tuple[str, Optional[Dict[str, Any]]]:
        digest = self.payload_hash(payload)
        row = self.conn.execute(
            "SELECT payload_hash, response FROM team_inbox_idempotency WHERE scope_key=?",
            (scope_key,),
        ).fetchone()
        if not row:
            return "new", None
        if row["payload_hash"] != digest:
            return "conflict", None
        return "replay", _loads(row["response"])

    def store_idempotency(self, scope_key: str, payload: Dict[str, Any], response: Dict[str, Any]) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO team_inbox_idempotency (scope_key, payload_hash, response) VALUES (?,?,?)",
                (scope_key, self.payload_hash(payload), _dumps(response)),
            )
            self.conn.commit()

    def upsert_meta(self, obligation_id: str, meta: Dict[str, Any]) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO team_inbox_meta (obligation_id, body) VALUES (?,?)",
                (obligation_id, _dumps(meta)),
            )
            self.conn.commit()

    def get_meta(self, obligation_id: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute("SELECT body FROM team_inbox_meta WHERE obligation_id=?", (obligation_id,)).fetchone()
        return _loads(row["body"]) if row else None

    def save_referral(self, referral: TeamReferral) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO team_referrals (referral_id, obligation_id, body) VALUES (?,?,?)",
                (referral.referral_id, referral.obligation_id, _dumps(referral.to_dict())),
            )
            self.conn.commit()

    def get_referral(self, referral_id: str) -> Optional[TeamReferral]:
        row = self.conn.execute("SELECT body FROM team_referrals WHERE referral_id=?", (referral_id,)).fetchone()
        if not row:
            return None
        return _referral_from_dict(_loads(row["body"]))

    def list_referrals_for_obligation(self, obligation_id: str) -> List[TeamReferral]:
        rows = self.conn.execute(
            "SELECT body FROM team_referrals WHERE obligation_id=? ORDER BY rowid ASC",
            (obligation_id,),
        ).fetchall()
        return [_referral_from_dict(_loads(r["body"])) for r in rows]

    def list_open_referrals(self) -> List[TeamReferral]:
        rows = self.conn.execute("SELECT body FROM team_referrals ORDER BY rowid ASC").fetchall()
        out = []
        for row in rows:
            ref = _referral_from_dict(_loads(row["body"]))
            if ref.status == ReferralStatus.OPEN:
                out.append(ref)
        return out

    def schedule_milestone(self, milestone: EscalationMilestone) -> bool:
        dedupe = f"{milestone.obligation_id}:{milestone.milestone_id}"
        try:
            with self._lock:
                self.conn.execute(
                    """
                    INSERT INTO team_escalation_milestones (dedupe_key, obligation_id, body, fire_at, applied)
                    VALUES (?,?,?,?,0)
                    """,
                    (dedupe, milestone.obligation_id, _dumps(milestone.to_dict()), milestone.fire_at),
                )
                self.conn.commit()
            return True
        except Exception:
            return False

    def list_due_milestones(self, before_iso: str) -> List[EscalationMilestone]:
        rows = self.conn.execute(
            """
            SELECT body FROM team_escalation_milestones
            WHERE applied=0 AND fire_at <= ?
            ORDER BY fire_at ASC, dedupe_key ASC
            """,
            (before_iso,),
        ).fetchall()
        return [_milestone_from_dict(_loads(r["body"])) for r in rows]

    def mark_milestone_applied(self, obligation_id: str, milestone_id: str, *, applied_at: str, escalation_id: str) -> bool:
        dedupe = f"{obligation_id}:{milestone_id}"
        with self._lock:
            cur = self.conn.execute(
                "SELECT body FROM team_escalation_milestones WHERE dedupe_key=? AND applied=0",
                (dedupe,),
            ).fetchone()
            if not cur:
                return False
            data = _loads(cur["body"])
            data["applied_at"] = applied_at
            data["applied_escalation_id"] = escalation_id
            self.conn.execute(
                "UPDATE team_escalation_milestones SET body=?, applied=1 WHERE dedupe_key=? AND applied=0",
                (_dumps(data), dedupe),
            )
            updated = self.conn.total_changes
            self.conn.commit()
            return updated > 0

    def append_transition(self, transition: TeamInboxTransition) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO team_inbox_transitions (transition_id, obligation_id, body) VALUES (?,?,?)",
                (transition.transition_id, transition.obligation_id, _dumps(transition.to_dict())),
            )
            self.conn.commit()

    def list_transitions(self, obligation_id: str) -> List[TeamInboxTransition]:
        rows = self.conn.execute(
            "SELECT body FROM team_inbox_transitions WHERE obligation_id=? ORDER BY rowid ASC",
            (obligation_id,),
        ).fetchall()
        out: List[TeamInboxTransition] = []
        for row in rows:
            data = _loads(row["body"])
            out.append(
                TeamInboxTransition(
                    transition_id=data["transition_id"],
                    obligation_id=data["obligation_id"],
                    kind=TeamInboxTransitionKind(data["kind"]),
                    actor_id=data["actor_id"],
                    occurred_at=data["occurred_at"],
                    detail=dict(data.get("detail") or {}),
                )
            )
        return out


def _referral_from_dict(data: Dict[str, Any]) -> TeamReferral:
    return TeamReferral(
        referral_id=data["referral_id"],
        obligation_id=data["obligation_id"],
        patient_id=data["patient_id"],
        department_id=data["department_id"],
        origin_team_id=data["origin_team_id"],
        origin_accountable_owner_id=data["origin_accountable_owner_id"],
        target_team_id=data["target_team_id"],
        status=ReferralStatus(data["status"]),
        opened_at=data["opened_at"],
        opened_by_actor_id=data["opened_by_actor_id"],
        covered_by_actor_id=data.get("covered_by_actor_id"),
        covered_at=data.get("covered_at"),
        history=list(data.get("history") or []),
    )


def _milestone_from_dict(data: Dict[str, Any]) -> EscalationMilestone:
    return EscalationMilestone(
        milestone_id=data["milestone_id"],
        obligation_id=data["obligation_id"],
        fire_at=data["fire_at"],
        urgency_label=data["urgency_label"],
        applied_at=data.get("applied_at"),
        applied_escalation_id=data.get("applied_escalation_id"),
    )