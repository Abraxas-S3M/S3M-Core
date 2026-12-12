"""SQLite integrative knowledge index — keyed by botanical name and ingredient."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import List, Optional

from src.medical.integrative.knowledge.models import IntegrativeKnowledgeFact

_NAME_NORMALIZE = re.compile(r"[^a-z0-9]+")


def normalize_botanical_key(name: str) -> str:
    # Apostrophes in common names (St John's wort) must not break token search.
    cleaned = name.lower().replace("'", "")
    return _NAME_NORMALIZE.sub(" ", cleaned).strip()


class IntegrativeKnowledgeStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path or "data/medical/integrative_knowledge/store.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_facts (
                    fact_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    search_blob TEXT NOT NULL,
                    ingredient TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_knowledge_search ON knowledge_facts (search_blob)"
            )
            conn.commit()

    def _search_blob(self, fact: IntegrativeKnowledgeFact) -> str:
        keys = [normalize_botanical_key(n) for n in fact.botanical_names if n]
        if fact.ingredient:
            keys.append(normalize_botanical_key(fact.ingredient))
        keys.append(normalize_botanical_key(fact.title))
        return " ".join(sorted(set(keys)))

    def upsert_fact(self, fact: IntegrativeKnowledgeFact) -> None:
        payload = fact.model_dump_json()
        blob = self._search_blob(fact)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_facts (
                    fact_id, source_id, tier, search_blob, ingredient, payload
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(fact_id) DO UPDATE SET
                    source_id=excluded.source_id,
                    tier=excluded.tier,
                    search_blob=excluded.search_blob,
                    ingredient=excluded.ingredient,
                    payload=excluded.payload
                """,
                (
                    fact.fact_id,
                    fact.source_id,
                    fact.tier.value,
                    blob,
                    fact.ingredient,
                    payload,
                ),
            )
            conn.commit()

    def search(
        self,
        query: str,
        *,
        source_id: Optional[str] = None,
        tier: Optional[str] = None,
        limit: int = 20,
    ) -> List[IntegrativeKnowledgeFact]:
        key = normalize_botanical_key(query)
        sql = "SELECT payload FROM knowledge_facts WHERE search_blob LIKE ?"
        params: List[object] = [f"%{key}%"]
        if source_id:
            sql += " AND source_id = ?"
            params.append(source_id)
        if tier:
            sql += " AND tier = ?"
            params.append(tier)
        sql += " ORDER BY fact_id LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [IntegrativeKnowledgeFact.model_validate_json(row["payload"]) for row in rows]

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM knowledge_facts").fetchone()
        return int(row["c"]) if row else 0

    def clear(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM knowledge_facts")
            conn.commit()


_STORE: Optional[IntegrativeKnowledgeStore] = None


def get_integrative_knowledge_store() -> IntegrativeKnowledgeStore:
    global _STORE
    if _STORE is None:
        _STORE = IntegrativeKnowledgeStore()
    return _STORE


def reset_integrative_knowledge_store_for_tests() -> None:
    global _STORE
    _STORE = None
