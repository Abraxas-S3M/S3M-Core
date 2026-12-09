"""SQLite append-only MEDX case ledger with transaction fencing for replay."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from src.medical.case.events import MedxEventType, normalize_event_type, validate_event_payload


@dataclass(frozen=True)
class MedxTransaction:
    txn_id: str
    txn_serial: int
    recorded_at: str
    tie_breaker: int


@dataclass(frozen=True)
class MedxPersistedEvent:
    event_id: str
    txn_id: str
    txn_serial: int
    event_index: int
    event_type: str
    payload: Dict[str, Any]
    clinical_event_time: Optional[str]


@dataclass(frozen=True)
class MedxCheckpoint:
    checkpoint_id: str
    case_id: str
    txn_serial: int
    label: str
    review_id: Optional[str]
    created_at: str


class MedxCaseStore:
    """Durable event store; workflow commits only through :meth:`commit_unit_of_work`."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock = RLock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.workflow_write_count = 0
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS medx_txn (
                    txn_id TEXT PRIMARY KEY,
                    txn_serial INTEGER NOT NULL UNIQUE,
                    recorded_at TEXT NOT NULL,
                    tie_breaker INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS medx_event (
                    event_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    txn_id TEXT NOT NULL,
                    txn_serial INTEGER NOT NULL,
                    event_index INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    clinical_event_time TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_medx_event_case_serial
                    ON medx_event(case_id, txn_serial, event_index);
                CREATE TABLE IF NOT EXISTS medx_checkpoint (
                    checkpoint_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    txn_serial INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    review_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_medx_checkpoint_case
                    ON medx_checkpoint(case_id, txn_serial);
                """
            )
            self._conn.commit()

    @contextmanager
    def read_snapshot(self) -> Iterator[sqlite3.Connection]:
        """Consistent read view for replay — single BEGIN DEFERRED transaction."""
        with self._lock:
            self._conn.execute("BEGIN DEFERRED")
            try:
                yield self._conn
            finally:
                self._conn.execute("ROLLBACK")

    def commit_unit_of_work(
        self,
        case_id: str,
        events: Sequence[Tuple[MedxEventType | str, Mapping[str, Any], Optional[str]]],
        *,
        recorded_at: Optional[str] = None,
        tie_breaker: int = 0,
    ) -> MedxTransaction:
        """Atomically append one committed unit of work (workflow write path)."""
        if not events:
            raise ValueError("commit_unit_of_work requires at least one event")
        ts = recorded_at or datetime.now(timezone.utc).isoformat()
        txn_id = str(uuid.uuid4())
        with self._lock:
            cur = self._conn.execute("SELECT COALESCE(MAX(txn_serial), 0) + 1 FROM medx_txn")
            txn_serial = int(cur.fetchone()[0])
            self._conn.execute(
                "INSERT INTO medx_txn(txn_id, txn_serial, recorded_at, tie_breaker) VALUES (?,?,?,?)",
                (txn_id, txn_serial, ts, tie_breaker),
            )
            for idx, (etype, payload, clinical_time) in enumerate(events):
                validate_event_payload(etype, payload)
                event_id = str(uuid.uuid4())
                merged = dict(payload)
                merged.setdefault("case_id", case_id)
                self._conn.execute(
                    """
                    INSERT INTO medx_event(
                        event_id, case_id, txn_id, txn_serial, event_index,
                        event_type, payload, clinical_event_time
                    ) VALUES (?,?,?,?,?,?,?,?)
                    """,
                    (
                        event_id,
                        case_id,
                        txn_id,
                        txn_serial,
                        idx,
                        normalize_event_type(etype).value,
                        json.dumps(merged, sort_keys=True, default=str),
                        clinical_time,
                    ),
                )
            self._conn.commit()
            self.workflow_write_count += 1
        return MedxTransaction(txn_id=txn_id, txn_serial=txn_serial, recorded_at=ts, tie_breaker=tie_breaker)

    def ensure_checkpoint(
        self,
        case_id: str,
        txn_serial: int,
        *,
        label: str,
        review_id: Optional[str] = None,
        checkpoint_id: Optional[str] = None,
    ) -> MedxCheckpoint:
        """Store durable checkpoint fencing all projections at txn_serial."""
        cid = checkpoint_id or str(uuid.uuid4())
        created = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO medx_checkpoint(
                    checkpoint_id, case_id, txn_serial, label, review_id, created_at
                ) VALUES (?,?,?,?,?,?)
                """,
                (cid, case_id, txn_serial, label, review_id, created),
            )
            self._conn.commit()
            self.workflow_write_count += 1
        return MedxCheckpoint(
            checkpoint_id=cid,
            case_id=case_id,
            txn_serial=txn_serial,
            label=label,
            review_id=review_id,
            created_at=created,
        )

    def get_checkpoint(self, checkpoint_id: str) -> Optional[MedxCheckpoint]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM medx_checkpoint WHERE checkpoint_id = ?", (checkpoint_id,)
            ).fetchone()
        if row is None:
            return None
        return MedxCheckpoint(
            checkpoint_id=row["checkpoint_id"],
            case_id=row["case_id"],
            txn_serial=int(row["txn_serial"]),
            label=row["label"],
            review_id=row["review_id"],
            created_at=row["created_at"],
        )

    def list_checkpoints(self, case_id: str) -> List[MedxCheckpoint]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM medx_checkpoint WHERE case_id = ? ORDER BY txn_serial",
                (case_id,),
            ).fetchall()
        return [
            MedxCheckpoint(
                checkpoint_id=r["checkpoint_id"],
                case_id=r["case_id"],
                txn_serial=int(r["txn_serial"]),
                label=r["label"],
                review_id=r["review_id"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def fetch_events_through(
        self, case_id: str, txn_serial_fence: int, *, conn: Optional[sqlite3.Connection] = None
    ) -> List[MedxPersistedEvent]:
        """Events visible at checkpoint — all events with txn_serial <= fence."""
        connection = conn or self._conn
        rows = connection.execute(
            """
            SELECT e.* FROM medx_event e
            WHERE e.case_id = ? AND e.txn_serial <= ?
            ORDER BY e.txn_serial, e.event_index
            """,
            (case_id, txn_serial_fence),
        ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def fetch_events_as_of_current(self, case_id: str) -> List[MedxPersistedEvent]:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(txn_serial), 0) FROM medx_event WHERE case_id = ?", (case_id,)
            ).fetchone()
        fence = int(row[0])
        return self.fetch_events_through(case_id, fence)

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> MedxPersistedEvent:
        return MedxPersistedEvent(
            event_id=row["event_id"],
            txn_id=row["txn_id"],
            txn_serial=int(row["txn_serial"]),
            event_index=int(row["event_index"]),
            event_type=row["event_type"],
            payload=json.loads(row["payload"]),
            clinical_event_time=row["clinical_event_time"],
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()