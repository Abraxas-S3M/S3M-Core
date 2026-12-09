"""Coordinator persistence — only validated aggregate envelopes."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


_SCHEMA = """
CREATE TABLE IF NOT EXISTS federated_runs (
    run_id TEXT PRIMARY KEY,
    cohort_id TEXT NOT NULL,
    cohort_revision TEXT NOT NULL,
    template_id TEXT NOT NULL,
    dimensions_json TEXT NOT NULL,
    bounded_parameters_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS federated_site_responses (
    run_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    envelope_json TEXT NOT NULL,
    PRIMARY KEY (run_id, site_id)
);
"""


class FederatedCoordinatorStore:
    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def save_run(
        self,
        *,
        run_id: str,
        cohort_id: str,
        cohort_revision: str,
        template_id: str,
        dimensions: Dict[str, str],
        bounded_parameters: Dict[str, Any],
        created_at: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO federated_runs(
                    run_id, cohort_id, cohort_revision, template_id,
                    dimensions_json, bounded_parameters_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    cohort_id,
                    cohort_revision,
                    template_id,
                    json.dumps(dimensions),
                    json.dumps(bounded_parameters),
                    created_at,
                ),
            )

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM federated_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        return {
            "run_id": str(row["run_id"]),
            "cohort_id": str(row["cohort_id"]),
            "cohort_revision": str(row["cohort_revision"]),
            "template_id": str(row["template_id"]),
            "dimensions": json.loads(str(row["dimensions_json"])),
            "bounded_parameters": json.loads(str(row["bounded_parameters_json"])),
            "created_at": str(row["created_at"]),
        }

    def save_site_response(self, *, run_id: str, site_id: str, envelope: Dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO federated_site_responses(run_id, site_id, envelope_json)
                VALUES (?, ?, ?)
                """,
                (run_id, site_id, json.dumps(envelope)),
            )

    def get_site_response(self, *, run_id: str, site_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT envelope_json FROM federated_site_responses WHERE run_id = ? AND site_id = ?",
                (run_id, site_id),
            ).fetchone()
        if row is None:
            return None
        return json.loads(str(row["envelope_json"]))

    def list_site_responses(self, run_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT site_id, envelope_json FROM federated_site_responses WHERE run_id = ?",
                (run_id,),
            ).fetchall()
        return [{"site_id": str(r["site_id"]), "envelope": json.loads(str(r["envelope_json"]))} for r in rows]