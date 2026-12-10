"""SQLite-backed durable store for obligations, transitions, and idempotent commands."""

from __future__ import annotations

import json
import os
import sqlite3
import hashlib
from contextlib import contextmanager
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional, Tuple
from uuid import uuid4

from src.medical.follow_up.models import (
    ClinicianObligation,
    ClosureEvidence,
    FindingRecord,
    FollowUpResult,
    ImpactRecord,
    ImpactKind,
    ObligationAction,
    ObligationStatus,
    ObligationTransition,
    PendingTransfer,
    ReopenKind,
)


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _json_loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


class FollowUpRepository:
    """Persists obligation state and append-only transitions in one WAL database."""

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
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS findings (
                    finding_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS impacts (
                    impact_id TEXT PRIMARY KEY,
                    finding_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS results (
                    result_id TEXT NOT NULL,
                    result_version INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY (result_id, result_version)
                );
                CREATE TABLE IF NOT EXISTS result_reviews (
                    review_id TEXT PRIMARY KEY,
                    result_id TEXT NOT NULL,
                    result_version INTEGER NOT NULL,
                    reviewer_id TEXT NOT NULL,
                    reviewed_at TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS obligations (
                    obligation_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL,
                    finding_id TEXT NOT NULL,
                    policy_id TEXT NOT NULL,
                    logical_key TEXT NOT NULL UNIQUE,
                    body TEXT NOT NULL,
                    accountable_owner_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    due_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_obligations_owner ON obligations(accountable_owner_id);
                CREATE INDEX IF NOT EXISTS idx_obligations_status ON obligations(status);
                CREATE TABLE IF NOT EXISTS transitions (
                    transition_id TEXT PRIMARY KEY,
                    obligation_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_transitions_obligation ON transitions(obligation_id);
                CREATE TABLE IF NOT EXISTS idempotency (
                    scope_key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    response TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reconciliation_queue (
                    job_id TEXT PRIMARY KEY,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    body TEXT NOT NULL,
                    state TEXT NOT NULL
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

    def obligation_revision(self, obligation_id: str) -> Optional[int]:
        row = self.conn.execute(
            "SELECT revision FROM obligations WHERE obligation_id=?",
            (obligation_id,),
        ).fetchone()
        if not row:
            return None
        return int(row["revision"])

    @staticmethod
    def payload_hash(payload: Dict[str, Any]) -> str:
        return hashlib.sha256(_json_dumps(payload).encode()).hexdigest()

    def save_finding(self, finding: FindingRecord) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO findings (finding_id, patient_id, body) VALUES (?,?,?)",
                (finding.finding_id, finding.patient_id, _json_dumps(finding.to_dict())),
            )

    def get_finding(self, finding_id: str) -> Optional[FindingRecord]:
        row = self.conn.execute("SELECT body FROM findings WHERE finding_id=?", (finding_id,)).fetchone()
        if not row:
            return None
        data = _json_loads(row["body"])
        return FindingRecord(
            finding_id=data["finding_id"],
            patient_id=data["patient_id"],
            finding_type=data["finding_type"],
            conclusion=data["conclusion"],
            revision=int(data["revision"]),
            recommendation=data["recommendation"],
        )

    def save_impact(self, impact: ImpactRecord) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO impacts (impact_id, finding_id, body) VALUES (?,?,?)",
                (impact.impact_id, impact.finding_id, _json_dumps(impact.to_dict())),
            )

    def get_impact(self, impact_id: str) -> Optional[ImpactRecord]:
        row = self.conn.execute("SELECT body FROM impacts WHERE impact_id=?", (impact_id,)).fetchone()
        if not row:
            return None
        data = _json_loads(row["body"])
        return ImpactRecord(
            impact_id=data["impact_id"],
            finding_id=data["finding_id"],
            patient_id=data["patient_id"],
            kind=ImpactKind(data["kind"]),
            finding_revision=int(data["finding_revision"]),
            summary=data["summary"],
            prior_conclusion=data.get("prior_conclusion"),
            new_conclusion=data.get("new_conclusion"),
            corrected_result_id=data.get("corrected_result_id"),
            corrected_result_version=data.get("corrected_result_version"),
        )

    def save_result(self, result: FollowUpResult) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO results (result_id, result_version, body) VALUES (?,?,?)",
                (result.result_id, result.result_version, _json_dumps(result.to_dict())),
            )

    def get_result(self, result_id: str, result_version: int) -> Optional[FollowUpResult]:
        row = self.conn.execute(
            "SELECT body FROM results WHERE result_id=? AND result_version=?",
            (result_id, result_version),
        ).fetchone()
        if not row:
            return None
        data = _json_loads(row["body"])
        return FollowUpResult(
            result_id=data["result_id"],
            patient_id=data["patient_id"],
            finding_id=data["finding_id"],
            result_version=int(data["result_version"]),
            kind=data["kind"],
            summary=data["summary"],
            withdrawn=bool(data.get("withdrawn", False)),
        )

    def save_review(self, review_id: str, result_id: str, result_version: int, reviewer_id: str, reviewed_at: str) -> None:
        body = {
            "review_id": review_id,
            "result_id": result_id,
            "result_version": result_version,
            "reviewer_id": reviewer_id,
            "reviewed_at": reviewed_at,
        }
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO result_reviews (review_id, result_id, result_version, reviewer_id, reviewed_at, body) VALUES (?,?,?,?,?,?)",
                (review_id, result_id, result_version, reviewer_id, reviewed_at, _json_dumps(body)),
            )

    def has_review(self, result_id: str, result_version: int, review_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM result_reviews WHERE result_id=? AND result_version=? AND review_id=?",
            (result_id, result_version, review_id),
        ).fetchone()
        return row is not None

    @staticmethod
    def logical_key(patient_id: str, finding_id: str, policy_id: str) -> str:
        return f"{patient_id}|{finding_id}|{policy_id}"

    def _obligation_from_row(self, row: sqlite3.Row) -> ClinicianObligation:
        data = _json_loads(row["body"])
        pending = data.get("pending_transfer")
        closure = data.get("closure_evidence")
        return ClinicianObligation(
            obligation_id=data["obligation_id"],
            patient_id=data["patient_id"],
            finding_id=data["finding_id"],
            policy_id=data["policy_id"],
            policy_version=int(data["policy_version"]),
            accountable_owner_id=data["accountable_owner_id"],
            status=ObligationStatus(data["status"]),
            revision=int(data["revision"]),
            due_at=data["due_at"],
            why_open=data["why_open"],
            linked_impact_ids=list(data.get("linked_impact_ids") or []),
            pending_transfer=PendingTransfer(**pending) if pending else None,
            closure_evidence=ClosureEvidence(**closure) if closure else None,
            prior_closure_snapshots=list(data.get("prior_closure_snapshots") or []),
            reopen_kind=ReopenKind(data["reopen_kind"]) if data.get("reopen_kind") else None,
            acknowledged_at=data.get("acknowledged_at"),
            site_id=data.get("site_id"),
            site_policy_release_ref=data.get("site_policy_release_ref"),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
        )

    def _write_obligation(self, conn: sqlite3.Connection, obligation: ClinicianObligation) -> None:
        logical = self.logical_key(obligation.patient_id, obligation.finding_id, obligation.policy_id)
        body = obligation.to_dict()
        conn.execute(
            """
            INSERT OR REPLACE INTO obligations
            (obligation_id, patient_id, finding_id, policy_id, logical_key, body,
             accountable_owner_id, status, revision, due_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                obligation.obligation_id,
                obligation.patient_id,
                obligation.finding_id,
                obligation.policy_id,
                logical,
                _json_dumps(body),
                obligation.accountable_owner_id,
                obligation.status.value,
                obligation.revision,
                obligation.due_at,
            ),
        )

    def save_obligation(self, obligation: ClinicianObligation) -> None:
        with self.transaction() as conn:
            self._write_obligation(conn, obligation)

    def atomic_obligation_update(
        self,
        obligation: ClinicianObligation,
        transition: ObligationTransition,
    ) -> None:
        """Append transition and persist obligation revision in one commit."""
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO transitions (transition_id, obligation_id, body) VALUES (?,?,?)",
                (transition.transition_id, transition.obligation_id, _json_dumps(transition.to_dict())),
            )
            self._write_obligation(conn, obligation)

    def get_obligation(self, obligation_id: str) -> Optional[ClinicianObligation]:
        row = self.conn.execute("SELECT body FROM obligations WHERE obligation_id=?", (obligation_id,)).fetchone()
        if not row:
            return None
        return self._obligation_from_row(row)

    def get_obligation_by_logical_key(self, patient_id: str, finding_id: str, policy_id: str) -> Optional[ClinicianObligation]:
        key = self.logical_key(patient_id, finding_id, policy_id)
        row = self.conn.execute("SELECT body FROM obligations WHERE logical_key=?", (key,)).fetchone()
        if not row:
            return None
        return self._obligation_from_row(row)

    def list_obligations(
        self,
        *,
        owner_id: Optional[str] = None,
        status: Optional[ObligationStatus] = None,
        patient_id: Optional[str] = None,
    ) -> List[ClinicianObligation]:
        clauses: List[str] = []
        params: List[Any] = []
        if owner_id:
            clauses.append("accountable_owner_id = ?")
            params.append(owner_id)
        if status:
            clauses.append("status = ?")
            params.append(status.value)
        if patient_id:
            clauses.append("patient_id = ?")
            params.append(patient_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(f"SELECT body FROM obligations {where}", params).fetchall()
        return [self._obligation_from_row(r) for r in rows]

    def append_transition(self, transition: ObligationTransition) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT INTO transitions (transition_id, obligation_id, body) VALUES (?,?,?)",
                (transition.transition_id, transition.obligation_id, _json_dumps(transition.to_dict())),
            )

    def list_transitions(self, obligation_id: str) -> List[ObligationTransition]:
        rows = self.conn.execute(
            "SELECT body FROM transitions WHERE obligation_id=? ORDER BY rowid ASC",
            (obligation_id,),
        ).fetchall()
        out: List[ObligationTransition] = []
        for row in rows:
            data = _json_loads(row["body"])
            out.append(
                ObligationTransition(
                    transition_id=data["transition_id"],
                    obligation_id=data["obligation_id"],
                    action=ObligationAction(data["action"]),
                    actor_id=data["actor_id"],
                    occurred_at=data["occurred_at"],
                    from_revision=int(data["from_revision"]),
                    to_revision=int(data["to_revision"]),
                    detail=dict(data.get("detail") or {}),
                )
            )
        return out

    def check_idempotency(self, scope_key: str, payload: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
        """Returns ('new'|'replay'|'conflict', cached_response)."""
        digest = self.payload_hash(payload)
        row = self.conn.execute(
            "SELECT payload_hash, response FROM idempotency WHERE scope_key=?",
            (scope_key,),
        ).fetchone()
        if not row:
            return "new", None
        if row["payload_hash"] != digest:
            return "conflict", None
        return "replay", _json_loads(row["response"])

    def store_idempotency(self, scope_key: str, payload: Dict[str, Any], response: Dict[str, Any]) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO idempotency (scope_key, payload_hash, response) VALUES (?,?,?)",
                (scope_key, self.payload_hash(payload), _json_dumps(response)),
            )

    def enqueue_reconciliation(self, dedupe_key: str, job: Dict[str, Any]) -> bool:
        job_id = str(uuid4())
        try:
            with self.transaction():
                self.conn.execute(
                    "INSERT INTO reconciliation_queue (job_id, dedupe_key, body, state) VALUES (?,?,?,?)",
                    (job_id, dedupe_key, _json_dumps(job), "pending"),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def list_pending_reconciliation(self) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT body FROM reconciliation_queue WHERE state='pending' ORDER BY rowid ASC"
        ).fetchall()
        return [_json_loads(r["body"]) for r in rows]

    def mark_reconciliation_done(self, dedupe_key: str) -> None:
        with self.transaction():
            self.conn.execute(
                "UPDATE reconciliation_queue SET state='done' WHERE dedupe_key=?",
                (dedupe_key,),
            )

    def close(self) -> None:
        self.conn.close()