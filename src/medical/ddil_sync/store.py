"""SQLite replica store for DDIL offline sync (runtime under data/medical/ddil_sync/)."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Iterator, List, Optional

from src.medical.ddil_sync.models import (
    ReconciliationTask,
    ReconciliationTaskStatus,
    SyncRecord,
    TransferSessionState,
)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    return json.loads(raw)


class DdilSyncStore:
    def __init__(self, db_path: str = ":memory:") -> None:
        self._path = db_path
        self._lock = RLock()
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._migrate()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn
            self._conn.commit()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sync_record (
                record_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sync_outbox (
                record_id TEXT PRIMARY KEY,
                priority_class TEXT NOT NULL,
                enqueued_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS applied_bundle (
                bundle_id TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reconciliation_task (
                task_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS transfer_session (
                session_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            """
        )

    def upsert_record(self, record: SyncRecord, *, enqueue: bool = True) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO sync_record(record_id, body) VALUES (?,?)",
                (record.record_id, _dumps(record.model_dump(mode="json"))),
            )
            if enqueue:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO sync_outbox(record_id, priority_class, enqueued_at)
                    VALUES (?,?,?)
                    """,
                    (
                        record.record_id,
                        record.priority_class.value,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )

    def get_record(self, record_id: str) -> Optional[SyncRecord]:
        row = self._conn.execute(
            "SELECT body FROM sync_record WHERE record_id=?",
            (record_id,),
        ).fetchone()
        if row is None:
            return None
        return SyncRecord.model_validate(_loads(row["body"], {}))

    def list_outbox(self, *, limit: int = 100) -> List[SyncRecord]:
        rows = self._conn.execute(
            """
            SELECT r.body, o.priority_class
            FROM sync_outbox o
            JOIN sync_record r ON r.record_id = o.record_id
            ORDER BY
                CASE o.priority_class
                    WHEN 'critical' THEN 0
                    WHEN 'high' THEN 1
                    WHEN 'routine' THEN 2
                    ELSE 3
                END,
                o.enqueued_at
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        records: List[SyncRecord] = []
        for row in rows:
            rec = SyncRecord.model_validate(_loads(row["body"], {}))
            records.append(rec)
        return records

    def clear_outbox_ids(self, record_ids: List[str]) -> None:
        if not record_ids:
            return
        placeholders = ",".join("?" for _ in record_ids)
        with self._tx():
            self._conn.execute(
                f"DELETE FROM sync_outbox WHERE record_id IN ({placeholders})",
                record_ids,
            )

    def mark_bundle_applied(self, bundle_id: str) -> bool:
        """Return False if bundle was already applied (idempotent replay guard)."""
        with self._tx():
            existing = self._conn.execute(
                "SELECT bundle_id FROM applied_bundle WHERE bundle_id=?",
                (bundle_id,),
            ).fetchone()
            if existing:
                return False
            self._conn.execute(
                "INSERT INTO applied_bundle(bundle_id, applied_at) VALUES (?,?)",
                (bundle_id, datetime.now(timezone.utc).isoformat()),
            )
            return True

    def is_bundle_applied(self, bundle_id: str) -> bool:
        row = self._conn.execute(
            "SELECT bundle_id FROM applied_bundle WHERE bundle_id=?",
            (bundle_id,),
        ).fetchone()
        return row is not None

    def save_reconciliation_task(self, task: ReconciliationTask) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO reconciliation_task(task_id, body) VALUES (?,?)",
                (task.task_id, _dumps(task.model_dump(mode="json"))),
            )

    def list_open_reconciliation_tasks(self) -> List[ReconciliationTask]:
        rows = self._conn.execute("SELECT body FROM reconciliation_task").fetchall()
        tasks: List[ReconciliationTask] = []
        for row in rows:
            task = ReconciliationTask.model_validate(_loads(row["body"], {}))
            if task.status == ReconciliationTaskStatus.OPEN:
                tasks.append(task)
        return tasks

    def get_transfer_session(self, session_id: str) -> Optional[TransferSessionState]:
        row = self._conn.execute(
            "SELECT body FROM transfer_session WHERE session_id=?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return TransferSessionState.model_validate(_loads(row["body"], {}))

    def save_transfer_session(self, state: TransferSessionState) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO transfer_session(session_id, body) VALUES (?,?)",
                (state.session_id, _dumps(state.model_dump(mode="json"))),
            )

    @staticmethod
    def new_task_id() -> str:
        return f"recon-{uuid.uuid4().hex[:16]}"
