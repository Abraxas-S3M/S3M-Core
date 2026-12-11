"""Versioned SQLite cache for knowledge records — append-only per content hash."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from src.medical.knowledge.connector import KnowledgeRecord


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


class KnowledgeCache:
    """Keyed by (source_id, record_id, content_sha256); TTL enforced per source."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._path = Path(db_path or "data/medical/knowledge/cache.db")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self._path), check_same_thread=False)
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
                CREATE TABLE IF NOT EXISTS knowledge_cache (
                    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL,
                    record_id TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    source_version TEXT NOT NULL,
                    licence TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    UNIQUE (source_id, record_id, content_sha256)
                );
                CREATE INDEX IF NOT EXISTS idx_knowledge_latest
                    ON knowledge_cache(source_id, record_id, retrieved_at DESC);
                """
            )

    def put(self, record: KnowledgeRecord, *, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        expires = datetime.now(timezone.utc).timestamp() + ttl_seconds
        expires_at = datetime.fromtimestamp(expires, tz=timezone.utc).replace(microsecond=0).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO knowledge_cache (
                    source_id, record_id, content_sha256, title, url, retrieved_at,
                    source_version, licence, payload_json, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.source_id,
                    record.record_id,
                    record.content_sha256,
                    record.title,
                    record.url,
                    record.retrieved_at,
                    record.source_version,
                    record.licence,
                    json.dumps(record.payload, sort_keys=True),
                    expires_at,
                ),
            )

    def get_latest_valid(self, source_id: str, record_id: str, *, now: Optional[datetime] = None) -> Optional[KnowledgeRecord]:
        now_dt = now or datetime.now(timezone.utc)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM knowledge_cache
                WHERE source_id = ? AND record_id = ?
                ORDER BY retrieved_at DESC, row_id DESC
                LIMIT 1
                """,
                (source_id, record_id),
            ).fetchone()
        if row is None:
            return None
        if _parse_iso(str(row["expires_at"])) < now_dt:
            return None
        return self._row_to_record(row)

    def list_valid_for_query(
        self,
        source_id: str,
        *,
        now: Optional[datetime] = None,
        limit: int = 50,
    ) -> List[KnowledgeRecord]:
        """Return latest valid row per record_id for a source (search cache warm path)."""
        now_dt = now or datetime.now(timezone.utc)
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT k.* FROM knowledge_cache k
                INNER JOIN (
                    SELECT record_id, MAX(retrieved_at) AS max_retrieved
                    FROM knowledge_cache
                    WHERE source_id = ?
                    GROUP BY record_id
                ) latest
                ON k.record_id = latest.record_id AND k.retrieved_at = latest.max_retrieved
                WHERE k.source_id = ?
                ORDER BY k.retrieved_at DESC
                LIMIT ?
                """,
                (source_id, source_id, limit),
            ).fetchall()
        out: List[KnowledgeRecord] = []
        for row in rows:
            if _parse_iso(str(row["expires_at"])) >= now_dt:
                out.append(self._row_to_record(row))
        return out

    def version_count(self, source_id: str, record_id: str) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_cache WHERE source_id = ? AND record_id = ?",
                (source_id, record_id),
            ).fetchone()
        return int(row["c"]) if row else 0

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> KnowledgeRecord:
        payload: Dict[str, Any] = json.loads(row["payload_json"])
        return KnowledgeRecord(
            source_id=str(row["source_id"]),
            record_id=str(row["record_id"]),
            title=str(row["title"]),
            url=str(row["url"]),
            retrieved_at=str(row["retrieved_at"]),
            source_version=str(row["source_version"]),
            licence=str(row["licence"]),
            payload=payload,
            content_sha256=str(row["content_sha256"]),
        )
