"""Hash-chained attestation store — gateway verifies id + output hash before external egress."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from threading import RLock
from typing import Iterator, Optional

from src.medical.deid.config import deid_store_path
from src.medical.deid.models import DeidAttestation, DeidMethod, ResidualRiskCheck

_GENESIS = "0" * 64


def _canonical_json(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def compute_content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class DeidAttestationStore:
    def __init__(self, db_path: str | None = None) -> None:
        self._path = db_path or deid_store_path()
        self._lock = RLock()
        if self._path != ":memory:":
            parent = os.path.dirname(self._path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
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
            CREATE TABLE IF NOT EXISTS deid_attestation (
                attestation_id TEXT PRIMARY KEY,
                body TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                entry_hash TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deid_chain_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                head_hash TEXT NOT NULL
            );
            """
        )
        self._conn.execute(
            "INSERT OR IGNORE INTO deid_chain_meta (id, head_hash) VALUES (1, ?)",
            (_GENESIS,),
        )

    def _head_hash(self) -> str:
        row = self._conn.execute("SELECT head_hash FROM deid_chain_meta WHERE id=1").fetchone()
        return str(row["head_hash"]) if row else _GENESIS

    def _set_head(self, entry_hash: str) -> None:
        self._conn.execute("UPDATE deid_chain_meta SET head_hash=? WHERE id=1", (entry_hash,))

    def append(self, attestation: DeidAttestation) -> None:
        body = _canonical_json(attestation.to_dict())
        prev = self._head_hash()
        entry_hash = hashlib.sha256(f"{prev}|{body}".encode("utf-8")).hexdigest()
        with self._tx():
            self._conn.execute(
                """
                INSERT INTO deid_attestation(attestation_id, body, recorded_at, prev_hash, entry_hash)
                VALUES (?,?,?,?,?)
                """,
                (
                    attestation.attestation_id,
                    body,
                    attestation.created_at,
                    prev,
                    entry_hash,
                ),
            )
            self._set_head(entry_hash)

    def get(self, attestation_id: str) -> Optional[DeidAttestation]:
        row = self._conn.execute(
            "SELECT body FROM deid_attestation WHERE attestation_id=?",
            (attestation_id.strip(),),
        ).fetchone()
        if row is None:
            return None
        data = json.loads(row["body"])
        return DeidAttestation(
            attestation_id=data["attestation_id"],
            method=DeidMethod(data["method"]),
            tool_versions=dict(data.get("tool_versions") or {}),
            config_sha256=data["config_sha256"],
            input_sha256=data["input_sha256"],
            output_sha256=data["output_sha256"],
            residual_risk_checks=ResidualRiskCheck(**data["residual_risk_checks"]),
            created_at=data["created_at"],
        )

    def verify_chain(self) -> dict[str, object]:
        rows = self._conn.execute(
            "SELECT body, prev_hash, entry_hash FROM deid_attestation ORDER BY rowid ASC"
        ).fetchall()
        expected_prev = _GENESIS
        for row in rows:
            body = row["body"]
            if row["prev_hash"] != expected_prev:
                return {"valid": False, "reason": "prev_hash_mismatch"}
            computed = hashlib.sha256(f"{expected_prev}|{body}".encode("utf-8")).hexdigest()
            if computed != row["entry_hash"]:
                return {"valid": False, "reason": "entry_hash_mismatch"}
            expected_prev = row["entry_hash"]
        if rows and expected_prev != self._head_hash():
            return {"valid": False, "reason": "head_hash_mismatch"}
        return {"valid": True, "entries": len(rows)}


def new_attestation_id() -> str:
    return f"deid-{uuid.uuid4().hex}"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
