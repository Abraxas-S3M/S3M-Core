"""Hash-chained security event store — tamper-evident sequence for SIEM gap detection."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.security_events.models import (
    EmitSecurityEventRequest,
    SecurityEventRecord,
    SecurityOutcome,
    SecuritySeverity,
)
from src.medical.security_events.pseudonym import patient_pseudonym

_LOCK = threading.RLock()


def _db_path() -> str:
    override = (os.environ.get("S3M_MEDX_SECURITY_EVENTS_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/security_events")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "chain.db")


@contextmanager
def _connect(path: str):
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _init(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS security_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            recorded_at TEXT NOT NULL,
            prev_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL,
            category TEXT NOT NULL,
            event_class TEXT NOT NULL,
            activity TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            actor_type TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_pseudonym TEXT,
            outcome TEXT NOT NULL,
            severity TEXT NOT NULL,
            source_module TEXT NOT NULL,
            metadata_json TEXT NOT NULL
        );
        """
    )


class SecurityEventStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._db_path = db_path or _db_path()

    def append(self, request: EmitSecurityEventRequest) -> SecurityEventRecord:
        recorded_at = datetime.now(timezone.utc).isoformat()
        pseudo = (
            patient_pseudonym(request.tenant_id, request.patient_ref)
            if request.patient_ref
            else None
        )
        meta_json = json.dumps(request.metadata, sort_keys=True, default=str)
        canonical = json.dumps(
            {
                "category": request.category,
                "event_class": request.event_class,
                "activity": request.activity,
                "actor_id": request.actor_id,
                "actor_type": request.actor_type,
                "tenant_id": request.tenant_id,
                "patient_pseudonym": pseudo,
                "outcome": request.outcome.value,
                "severity": request.severity.value,
                "source_module": request.source_module,
                "metadata_json": meta_json,
            },
            sort_keys=True,
        )
        with _LOCK:
            with _connect(self._db_path) as conn:
                _init(conn)
                row = conn.execute(
                    "SELECT entry_hash FROM security_events ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                prev_hash = str(row["entry_hash"]) if row else "0" * 64
                entry_hash = hashlib.sha256(
                    f"{prev_hash}|{recorded_at}|{canonical}".encode()
                ).hexdigest()
                conn.execute(
                    """
                    INSERT INTO security_events (
                        recorded_at, prev_hash, entry_hash, category, event_class, activity,
                        actor_id, actor_type, tenant_id, patient_pseudonym, outcome, severity,
                        source_module, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        recorded_at,
                        prev_hash,
                        entry_hash,
                        request.category,
                        request.event_class,
                        request.activity,
                        request.actor_id,
                        request.actor_type,
                        request.tenant_id,
                        pseudo,
                        request.outcome.value,
                        request.severity.value,
                        request.source_module,
                        meta_json,
                    ),
                )
                seq = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        return SecurityEventRecord(
            seq=seq,
            recorded_at=recorded_at,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
            category=request.category,
            event_class=request.event_class,
            activity=request.activity,
            actor_id=request.actor_id,
            actor_type=request.actor_type,
            tenant_id=request.tenant_id,
            patient_pseudonym=pseudo,
            outcome=request.outcome,
            severity=request.severity,
            source_module=request.source_module,
            metadata=dict(request.metadata),
        )

    def get(self, seq: int) -> Optional[SecurityEventRecord]:
        with _LOCK:
            with _connect(self._db_path) as conn:
                _init(conn)
                row = conn.execute(
                    "SELECT * FROM security_events WHERE seq = ?", (seq,)
                ).fetchone()
        if row is None:
            return None
        meta_inner = json.loads(row["metadata_json"])
        if not isinstance(meta_inner, dict):
            meta_inner = {}
        return SecurityEventRecord(
            seq=int(row["seq"]),
            recorded_at=str(row["recorded_at"]),
            prev_hash=str(row["prev_hash"]),
            entry_hash=str(row["entry_hash"]),
            category=str(row["category"]),
            event_class=str(row["event_class"]),
            activity=str(row["activity"]),
            actor_id=str(row["actor_id"]),
            actor_type=str(row["actor_type"]),
            tenant_id=str(row["tenant_id"]),
            patient_pseudonym=row["patient_pseudonym"],
            outcome=SecurityOutcome(str(row["outcome"])),
            severity=SecuritySeverity(str(row["severity"])),
            source_module=str(row["source_module"]),
            metadata=meta_inner,
        )

    def list_since(self, after_seq: int = 0, *, limit: int = 500) -> List[SecurityEventRecord]:
        with _LOCK:
            with _connect(self._db_path) as conn:
                _init(conn)
                rows = conn.execute(
                    """
                    SELECT * FROM security_events WHERE seq > ? ORDER BY seq ASC LIMIT ?
                    """,
                    (after_seq, limit),
                ).fetchall()
        out: List[SecurityEventRecord] = []
        for row in rows:
            rec = self.get(int(row["seq"]))
            if rec:
                out.append(rec)
        return out

    def verify_chain(self) -> Dict[str, Any]:
        """Detect sequence gaps or hash breaks — receivers use the same checks on exported seq."""
        with _LOCK:
            with _connect(self._db_path) as conn:
                _init(conn)
                rows = conn.execute(
                    """
                    SELECT seq, prev_hash, entry_hash, recorded_at, category, event_class, activity,
                           actor_id, actor_type, tenant_id, patient_pseudonym, outcome, severity,
                           source_module, metadata_json
                    FROM security_events ORDER BY seq
                    """
                ).fetchall()
        expected_prev = "0" * 64
        last_seq = 0
        breaks: List[Dict[str, Any]] = []
        for row in rows:
            seq = int(row["seq"])
            if last_seq and seq != last_seq + 1:
                breaks.append({"type": "sequence_gap", "expected": last_seq + 1, "got": seq})
            if str(row["prev_hash"]) != expected_prev:
                breaks.append({"type": "prev_hash_mismatch", "seq": seq})
            meta_json = str(row["metadata_json"])
            recorded_at = str(row["recorded_at"])
            canonical = json.dumps(
                {
                    "category": str(row["category"]),
                    "event_class": str(row["event_class"]),
                    "activity": str(row["activity"]),
                    "actor_id": str(row["actor_id"]),
                    "actor_type": str(row["actor_type"]),
                    "tenant_id": str(row["tenant_id"]),
                    "patient_pseudonym": row["patient_pseudonym"],
                    "outcome": str(row["outcome"]),
                    "severity": str(row["severity"]),
                    "source_module": str(row["source_module"]),
                    "metadata_json": meta_json,
                },
                sort_keys=True,
            )
            calc = hashlib.sha256(f"{expected_prev}|{recorded_at}|{canonical}".encode()).hexdigest()
            if calc != str(row["entry_hash"]):
                breaks.append({"type": "entry_hash_mismatch", "seq": seq})
            expected_prev = str(row["entry_hash"])
            last_seq = seq
        return {"ok": not breaks, "breaks": breaks, "last_seq": last_seq}


@lru_cache(maxsize=1)
def get_security_event_store() -> SecurityEventStore:
    return SecurityEventStore()
