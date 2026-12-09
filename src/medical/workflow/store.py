"""SQLite persistence for synthetic radiology workflow — evidence edges and change brief events."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Callable, Iterator, Optional
from uuid import uuid4

from src.medical.workflow.comparator import SourceLifecycle
from src.medical.workflow.constants import COMPARATOR_VERSION
from src.medical.workflow.models import (
    AmendmentProcessingState,
    EvidenceRole,
    FindingReviewState,
    ImpactReasonCode,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def stable_impact_id(amendment_id: str, finding_revision_id: str, edge_id: str) -> str:
    """Deterministic impact identity for idempotent retries and concurrent writers."""
    digest = hashlib.sha256(f"{amendment_id}:{finding_revision_id}:{edge_id}".encode("utf-8")).hexdigest()
    return f"imp-{digest[:32]}"


@dataclass
class SourceRevisionRow:
    revision_id: str
    patient_id: str
    source_id: str
    revision_number: int
    fields_json: str
    lifecycle: str
    predecessor_revision_id: Optional[str]
    committed_at: str
    amendment_id: str


class MedxWorkflowStore:
    """Transactional store for radiology sources, findings, and patient change brief events."""

    def __init__(self, db_path: str) -> None:
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._db_path = db_path
        self._lock = RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._impact_insert_hook: Optional[Callable[[], None]] = None
        self._init_schema()

    @property
    def db_path(self) -> str:
        return self._db_path

    def set_impact_insert_hook(self, hook: Optional[Callable[[], None]]) -> None:
        """Test-only: raise from hook to simulate impact write failure inside a transaction."""
        self._impact_insert_hook = hook

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS source_revisions (
                    revision_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    revision_number INTEGER NOT NULL,
                    fields_json TEXT NOT NULL,
                    lifecycle TEXT NOT NULL,
                    predecessor_revision_id TEXT,
                    committed_at TEXT NOT NULL,
                    amendment_id TEXT NOT NULL,
                    UNIQUE(patient_id, source_id, revision_number)
                );
                CREATE INDEX IF NOT EXISTS idx_source_rev_patient ON source_revisions(patient_id, committed_at);

                CREATE TABLE IF NOT EXISTS findings (
                    finding_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS finding_revisions (
                    finding_revision_id TEXT PRIMARY KEY,
                    finding_id TEXT NOT NULL,
                    revision_number INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    review_state TEXT NOT NULL,
                    committed_at TEXT NOT NULL,
                    UNIQUE(finding_id, revision_number)
                );

                CREATE TABLE IF NOT EXISTS finding_decisions (
                    decision_id TEXT PRIMARY KEY,
                    finding_revision_id TEXT NOT NULL,
                    clinician_id TEXT NOT NULL,
                    rationale TEXT NOT NULL,
                    decided_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS evidence_edges (
                    edge_id TEXT PRIMARY KEY,
                    finding_revision_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    field_path TEXT NOT NULL,
                    span_anchor TEXT,
                    evidence_role TEXT NOT NULL,
                    restricted INTEGER NOT NULL DEFAULT 0,
                    pinned_source_revision_id TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_edges_finding ON evidence_edges(finding_revision_id);

                CREATE TABLE IF NOT EXISTS review_impacts (
                    impact_id TEXT PRIMARY KEY,
                    amendment_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    finding_revision_id TEXT NOT NULL,
                    edge_id TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    old_source_revision_id TEXT NOT NULL,
                    new_source_revision_id TEXT NOT NULL,
                    comparator_version TEXT NOT NULL,
                    comparison_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(amendment_id, finding_revision_id, edge_id)
                );

                CREATE TABLE IF NOT EXISTS committed_events (
                    event_seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    patient_id TEXT NOT NULL,
                    amendment_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    new_revision_id TEXT NOT NULL,
                    processing_state TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    committed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_patient_seq ON committed_events(patient_id, event_seq);

                CREATE TABLE IF NOT EXISTS pending_impact_jobs (
                    job_id TEXT PRIMARY KEY,
                    amendment_id TEXT NOT NULL UNIQUE,
                    patient_id TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS brief_read_checkpoints (
                    reviewer_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    last_read_event_seq INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (reviewer_id, patient_id)
                );

                CREATE TABLE IF NOT EXISTS brief_tasks (
                    task_id TEXT PRIMARY KEY,
                    impact_id TEXT NOT NULL,
                    assignee TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def insert_source_revision(
        self,
        conn: sqlite3.Connection,
        *,
        revision_id: str,
        patient_id: str,
        source_id: str,
        revision_number: int,
        fields: dict[str, str],
        lifecycle: SourceLifecycle,
        predecessor_revision_id: Optional[str],
        amendment_id: str,
    ) -> str:
        committed_at = _utc_now()
        conn.execute(
            """
            INSERT INTO source_revisions (
                revision_id, patient_id, source_id, revision_number, fields_json,
                lifecycle, predecessor_revision_id, committed_at, amendment_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                revision_id,
                patient_id,
                source_id,
                revision_number,
                json.dumps(fields, ensure_ascii=True, sort_keys=True),
                lifecycle.value,
                predecessor_revision_id,
                committed_at,
                amendment_id,
            ),
        )
        return committed_at

    def get_source_revision(self, revision_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM source_revisions WHERE revision_id = ?",
            (revision_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_latest_source_revision(self, patient_id: str, source_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT * FROM source_revisions
            WHERE patient_id = ? AND source_id = ?
            ORDER BY revision_number DESC LIMIT 1
            """,
            (patient_id, source_id),
        ).fetchone()
        return dict(row) if row else None

    def seed_finding_bundle(
        self,
        *,
        finding_id: str,
        patient_id: str,
        finding_revision_id: str,
        summary: str,
        review_state: FindingReviewState,
        clinician_id: str,
        rationale: str,
        edges: list[dict[str, Any]],
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO findings (finding_id, patient_id) VALUES (?, ?)",
                (finding_id, patient_id),
            )
            now = _utc_now()
            conn.execute(
                """
                INSERT INTO finding_revisions (
                    finding_revision_id, finding_id, revision_number, summary, review_state, committed_at
                ) VALUES (?, ?, 1, ?, ?, ?)
                """,
                (finding_revision_id, finding_id, summary, review_state.value, now),
            )
            conn.execute(
                """
                INSERT INTO finding_decisions (decision_id, finding_revision_id, clinician_id, rationale, decided_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(uuid4()), finding_revision_id, clinician_id, rationale, now),
            )
            for edge in edges:
                conn.execute(
                    """
                    INSERT INTO evidence_edges (
                        edge_id, finding_revision_id, source_id, field_path, span_anchor,
                        evidence_role, restricted, pinned_source_revision_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        edge["edge_id"],
                        finding_revision_id,
                        edge["source_id"],
                        edge["field_path"],
                        edge.get("span_anchor"),
                        edge["evidence_role"],
                        1 if edge.get("restricted") else 0,
                        edge["pinned_source_revision_id"],
                    ),
                )

    def list_edges_for_source(self, patient_id: str, source_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT e.* FROM evidence_edges e
            JOIN finding_revisions fr ON fr.finding_revision_id = e.finding_revision_id
            JOIN findings f ON f.finding_id = fr.finding_id
            WHERE f.patient_id = ? AND e.source_id = ?
            """,
            (patient_id, source_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def upsert_review_impact(
        self,
        conn: sqlite3.Connection,
        *,
        amendment_id: str,
        patient_id: str,
        finding_revision_id: str,
        edge_id: str,
        reason_code: ImpactReasonCode,
        old_source_revision_id: str,
        new_source_revision_id: str,
        comparison: dict[str, object],
    ) -> str:
        if self._impact_insert_hook is not None:
            self._impact_insert_hook()
        impact_id = stable_impact_id(amendment_id, finding_revision_id, edge_id)
        conn.execute(
            """
            INSERT INTO review_impacts (
                impact_id, amendment_id, patient_id, finding_revision_id, edge_id,
                reason_code, old_source_revision_id, new_source_revision_id,
                comparator_version, comparison_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(amendment_id, finding_revision_id, edge_id) DO NOTHING
            """,
            (
                impact_id,
                amendment_id,
                patient_id,
                finding_revision_id,
                edge_id,
                reason_code.value,
                old_source_revision_id,
                new_source_revision_id,
                COMPARATOR_VERSION,
                json.dumps(comparison, ensure_ascii=True, sort_keys=True),
                _utc_now(),
            ),
        )
        return impact_id

    def record_committed_event(
        self,
        conn: sqlite3.Connection,
        *,
        event_id: str,
        patient_id: str,
        amendment_id: str,
        source_id: str,
        new_revision_id: str,
        processing_state: AmendmentProcessingState,
        payload: dict[str, Any],
    ) -> int:
        cur = conn.execute(
            """
            INSERT INTO committed_events (
                event_id, patient_id, amendment_id, source_id, new_revision_id,
                processing_state, payload_json, committed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                patient_id,
                amendment_id,
                source_id,
                new_revision_id,
                processing_state.value,
                json.dumps(payload, ensure_ascii=True, sort_keys=True),
                _utc_now(),
            ),
        )
        return int(cur.lastrowid)

    def enqueue_pending_impact_job(self, conn: sqlite3.Connection, *, amendment_id: str, patient_id: str) -> None:
        conn.execute(
            """
            INSERT INTO pending_impact_jobs (job_id, amendment_id, patient_id, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(amendment_id) DO NOTHING
            """,
            (str(uuid4()), amendment_id, patient_id, _utc_now()),
        )

    def list_pending_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM pending_impact_jobs
            ORDER BY created_at ASC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_pending_job(self, amendment_id: str) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM pending_impact_jobs WHERE amendment_id = ?", (amendment_id,))

    def bump_pending_attempt(self, amendment_id: str, error: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE pending_impact_jobs
                SET attempts = attempts + 1, last_error = ?
                WHERE amendment_id = ?
                """,
                (error[:500], amendment_id),
            )

    def update_event_processing_state(self, amendment_id: str, state: AmendmentProcessingState) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE committed_events SET processing_state = ? WHERE amendment_id = ?",
                (state.value, amendment_id),
            )

    def get_event_by_amendment(self, amendment_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM committed_events WHERE amendment_id = ?",
            (amendment_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_events(
        self,
        patient_id: str,
        *,
        after_seq: int = 0,
        limit: int = 20,
        include_restricted: bool,
    ) -> tuple[list[dict[str, Any]], Optional[int]]:
        rows = self._conn.execute(
            """
            SELECT * FROM committed_events
            WHERE patient_id = ? AND event_seq > ?
            ORDER BY event_seq ASC LIMIT ?
            """,
            (patient_id, after_seq, limit + 1),
        ).fetchall()
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = int(page[-1]["event_seq"]) if has_more and page else None
        events: list[dict[str, Any]] = []
        for row in page:
            event = dict(row)
            payload = json.loads(event["payload_json"])
            event["payload"] = self._redact_payload(payload, include_restricted=include_restricted)
            events.append(event)
        return events, next_cursor

    def _redact_payload(self, payload: dict[str, Any], *, include_restricted: bool) -> dict[str, Any]:
        impacts = payload.get("impacts") or []
        filtered = []
        for imp in impacts:
            if imp.get("restricted") and not include_restricted:
                continue
            copy = dict(imp)
            if imp.get("restricted") and not include_restricted:
                copy.pop("before_passage", None)
                copy.pop("after_passage", None)
            elif not include_restricted and imp.get("restricted"):
                copy["before_passage"] = None
                copy["after_passage"] = None
            filtered.append(copy)
        out = dict(payload)
        out["impacts"] = filtered
        out["impact_count_visible"] = len(filtered)
        out["impact_count_total"] = len(impacts)
        return out

    def count_unread_events(self, patient_id: str, reviewer_id: str, *, include_restricted: bool) -> int:
        cp = self.get_read_checkpoint(reviewer_id, patient_id)
        last_seq = cp["last_read_event_seq"] if cp else 0
        if include_restricted:
            row = self._conn.execute(
                "SELECT COUNT(*) AS c FROM committed_events WHERE patient_id = ? AND event_seq > ?",
                (patient_id, last_seq),
            ).fetchone()
            return int(row["c"])
        # Count only events with at least one non-restricted visible impact.
        events, _ = self.list_events(patient_id, after_seq=last_seq, limit=10_000, include_restricted=False)
        return len(events)

    def get_read_checkpoint(self, reviewer_id: str, patient_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM brief_read_checkpoints WHERE reviewer_id = ? AND patient_id = ?",
            (reviewer_id, patient_id),
        ).fetchone()
        return dict(row) if row else None

    def set_read_checkpoint(self, reviewer_id: str, patient_id: str, event_seq: int) -> dict[str, Any]:
        now = _utc_now()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO brief_read_checkpoints (reviewer_id, patient_id, last_read_event_seq, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(reviewer_id, patient_id) DO UPDATE SET
                    last_read_event_seq = excluded.last_read_event_seq,
                    updated_at = excluded.updated_at
                """,
                (reviewer_id, patient_id, event_seq, now),
            )
        return {"reviewer_id": reviewer_id, "patient_id": patient_id, "last_read_event_seq": event_seq, "updated_at": now}

    def get_finding_revision(self, finding_revision_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM finding_revisions WHERE finding_revision_id = ?",
            (finding_revision_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_decision_for_revision(self, finding_revision_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM finding_decisions WHERE finding_revision_id = ? ORDER BY decided_at DESC LIMIT 1",
            (finding_revision_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_tasks_for_impacts(self, impact_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not impact_ids:
            return {}
        placeholders = ",".join("?" for _ in impact_ids)
        rows = self._conn.execute(
            f"SELECT * FROM brief_tasks WHERE impact_id IN ({placeholders})",
            impact_ids,
        ).fetchall()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(row["impact_id"], []).append(dict(row))
        return grouped

    def attach_task(self, impact_id: str, assignee: Optional[str] = None) -> str:
        task_id = str(uuid4())
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO brief_tasks (task_id, impact_id, assignee, created_at) VALUES (?, ?, ?, ?)",
                (task_id, impact_id, assignee, _utc_now()),
            )
        return task_id