"""SQLite persistence for MEDX research workspace."""

from __future__ import annotations

import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from threading import RLock

from src.medical.research.constants import RESEARCH_SCHEMA_VERSION

_DEFAULT_DB = Path("data/medx_demo/research_workspace.sqlite3")
_ENV_DB = "MEDX_RESEARCH_DB_PATH"
_lock = RLock()


def research_db_path() -> Path:
    raw = (os.environ.get(_ENV_DB) or "").strip()
    return Path(raw) if raw else _DEFAULT_DB


def reset_research_connection_cache() -> None:
    get_research_connection.cache_clear()


@lru_cache(maxsize=1)
def get_research_connection() -> sqlite3.Connection:
    path = research_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with _lock:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def migrate_research_schema(conn: sqlite3.Connection | None = None) -> None:
    db = conn or get_research_connection()
    with _lock:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS medx_research_schema_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS medx_research_purpose_grant (
                approval_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                study_purpose TEXT NOT NULL,
                cohort_approval_id TEXT NOT NULL,
                approved_cohort_version TEXT NOT NULL,
                policy_version TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                approved_by TEXT NOT NULL,
                export_allowed INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS medx_cohort_approval (
                cohort_approval_id TEXT NOT NULL,
                version TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                label TEXT NOT NULL,
                criteria_json TEXT NOT NULL,
                digest TEXT NOT NULL,
                PRIMARY KEY (cohort_approval_id, version)
            );

            CREATE TABLE IF NOT EXISTS medx_federated_aggregate (
                aggregate_id TEXT NOT NULL,
                version TEXT NOT NULL,
                site_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                checkpoint_id TEXT NOT NULL,
                digest TEXT NOT NULL,
                counts_json TEXT NOT NULL,
                superseded_by_version TEXT,
                PRIMARY KEY (aggregate_id, version, site_id)
            );

            CREATE TABLE IF NOT EXISTS medx_research_study_run (
                run_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                state TEXT NOT NULL,
                study_purpose TEXT NOT NULL,
                manifest_json TEXT NOT NULL,
                numerical_output_json TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                validation_errors_json TEXT NOT NULL,
                shape_valid INTEGER NOT NULL,
                interrupted INTEGER NOT NULL,
                prior_run_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_research_run_tenant ON medx_research_study_run(tenant_id, state);
            """
        )
        row = db.execute("SELECT version FROM medx_research_schema_meta WHERE id=1;").fetchone()
        if row is None:
            db.execute(
                "INSERT INTO medx_research_schema_meta (id, version) VALUES (1, ?);",
                (RESEARCH_SCHEMA_VERSION,),
            )
        db.commit()