"""SQLite persistence for literature queries (runtime under data/medical/)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional

from src.medical.literature.models import EvidenceSummary, LiteratureQueryResponse, RetrievedRecord


class LiteratureStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = Path(db_path or "data/medical/literature/store.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS literature_queries (
                    query_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS literature_evidence (
                    evidence_id TEXT PRIMARY KEY,
                    query_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )

    def save_query(self, response: LiteratureQueryResponse, records: List[RetrievedRecord]) -> None:
        payload = response.model_dump()
        payload["records"] = [r.model_dump() for r in records]
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO literature_queries(query_id, payload_json) VALUES (?, ?)",
                (response.query_id, json.dumps(payload)),
            )
            for summary in response.summaries:
                conn.execute(
                    "INSERT OR REPLACE INTO literature_evidence(evidence_id, query_id, payload_json) VALUES (?, ?, ?)",
                    (
                        summary.evidence_id,
                        response.query_id,
                        json.dumps(summary.model_dump()),
                    ),
                )

    def get_query(self, query_id: str) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM literature_queries WHERE query_id = ?",
                (query_id,),
            ).fetchone()
        if not row:
            return None
        return json.loads(row[0])

    def get_evidence(self, evidence_id: str) -> Optional[EvidenceSummary]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM literature_evidence WHERE evidence_id = ?",
                (evidence_id,),
            ).fetchone()
        if not row:
            return None
        return EvidenceSummary.model_validate(json.loads(row[0]))

    def get_evidence_with_records(self, evidence_id: str) -> tuple[EvidenceSummary, List[RetrievedRecord]] | None:
        summary = self.get_evidence(evidence_id)
        if summary is None:
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM literature_queries WHERE query_id = ("
                "SELECT query_id FROM literature_evidence WHERE evidence_id = ?)",
                (evidence_id,),
            ).fetchone()
        if not row:
            return summary, []
        payload = json.loads(row[0])
        records = [RetrievedRecord.model_validate(r) for r in payload.get("records", [])]
        if summary.pmids:
            pmid_set = set(summary.pmids)
            records = [r for r in records if r.ref_id in pmid_set]
        return summary, records


_STORE: LiteratureStore | None = None


def get_literature_store(db_path: str | None = None) -> LiteratureStore:
    global _STORE
    if db_path is not None:
        return LiteratureStore(db_path=db_path)
    if _STORE is None:
        _STORE = LiteratureStore()
    return _STORE


def reset_literature_store_for_tests() -> None:
    global _STORE
    _STORE = None
