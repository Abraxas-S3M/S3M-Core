"""SQLite persistence for molecular hypothesis experiments (runtime under data/medical/)."""

from __future__ import annotations

import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.research_lab.models import (
    ExperimentRunState,
    ExperimentSpec,
    ResearchLabOutputRecord,
    ReproducibilityManifest,
    ValidatedStudyRecord,
)

_DEFAULT_DB = Path("data/medical/research_lab/store.db")


def research_lab_db_path() -> Path:
    import os

    raw = os.environ.get("MEDX_RESEARCH_LAB_DB_PATH", "").strip()
    if raw:
        return Path(raw)
    return _DEFAULT_DB


def reset_research_lab_connection_cache() -> None:
    get_research_lab_connection.cache_clear()


@lru_cache(maxsize=1)
def get_research_lab_connection() -> sqlite3.Connection:
    path = research_lab_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def migrate_research_lab_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    db = conn or get_research_lab_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_research_lab_experiment (
            experiment_id TEXT PRIMARY KEY,
            spec_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS medx_research_lab_run (
            run_id TEXT PRIMARY KEY,
            experiment_id TEXT NOT NULL,
            state TEXT NOT NULL,
            manifest_json TEXT,
            output_json TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (experiment_id) REFERENCES medx_research_lab_experiment(experiment_id)
        );
        CREATE TABLE IF NOT EXISTS medx_research_lab_promotion (
            study_record_id TEXT PRIMARY KEY,
            record_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    db.commit()


class ResearchLabStore:
    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn or get_research_lab_connection()
        migrate_research_lab_schema(self._conn)

    def save_experiment(self, *, experiment_id: str, spec: ExperimentSpec, created_at: str) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO medx_research_lab_experiment (experiment_id, spec_json, created_at)
            VALUES (?, ?, ?)
            """,
            (experiment_id, spec.canonical_json(), created_at),
        )
        self._conn.commit()

    def get_experiment(self, experiment_id: str) -> Optional[ExperimentSpec]:
        row = self._conn.execute(
            "SELECT spec_json FROM medx_research_lab_experiment WHERE experiment_id = ?",
            (experiment_id,),
        ).fetchone()
        if row is None:
            return None
        return ExperimentSpec.model_validate_json(row["spec_json"])

    def save_run(
        self,
        *,
        run_id: str,
        experiment_id: str,
        state: ExperimentRunState,
        manifest: Optional[ReproducibilityManifest],
        output: Optional[ResearchLabOutputRecord],
        created_at: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO medx_research_lab_run
            (run_id, experiment_id, state, manifest_json, output_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                experiment_id,
                state.value,
                manifest.model_dump_json() if manifest else None,
                output.model_dump_json() if output else None,
                created_at,
            ),
        )
        self._conn.commit()

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM medx_research_lab_run WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def list_runs(self, experiment_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT run_id, state, created_at FROM medx_research_lab_run WHERE experiment_id = ? ORDER BY created_at",
            (experiment_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def save_validated_study(self, record: ValidatedStudyRecord, *, created_at: str) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO medx_research_lab_promotion (study_record_id, record_json, created_at)
            VALUES (?, ?, ?)
            """,
            (record.study_record_id, record.model_dump_json(), created_at),
        )
        self._conn.commit()
