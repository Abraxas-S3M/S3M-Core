"""SQLite store for prior-authorization packet drafts (runtime under data/medical/)."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Optional

_lock = threading.RLock()


class PayerStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = Path(db_path or "data/medical/payer/store.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self):
        with _lock:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS payer_packets (
                    packet_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    bundle_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_packet(self, *, kind: str, bundle: Dict[str, Any]) -> str:
        packet_id = f"pkt-{uuid.uuid4().hex[:16]}"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO payer_packets(packet_id, kind, bundle_json, created_at) VALUES (?,?,?,datetime('now'))",
                (packet_id, kind, json.dumps(bundle)),
            )
        return packet_id

    def get_packet(self, packet_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT packet_id, kind, bundle_json FROM payer_packets WHERE packet_id=?",
                (packet_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "packet_id": row["packet_id"],
            "kind": row["kind"],
            "bundle": json.loads(row["bundle_json"]),
        }


_store_singleton: PayerStore | None = None


def get_payer_store(db_path: str | None = None) -> PayerStore:
    global _store_singleton
    if db_path is not None:
        return PayerStore(db_path)
    if _store_singleton is None:
        _store_singleton = PayerStore()
    return _store_singleton


def reset_payer_store_for_tests() -> None:
    global _store_singleton
    _store_singleton = None
