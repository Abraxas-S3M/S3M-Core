"""SQLite persistence for versioned MEDX access grants and authorization decisions."""

from __future__ import annotations

import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from threading import RLock

_ENV_DB = "S3M_MEDX_ACCESS_LIFECYCLE_DB"
_DEFAULT_DB = Path("data/medx_demo/access_lifecycle.sqlite3")
_lock = RLock()


def resolve_db_path() -> Path:
    raw = (os.environ.get(_ENV_DB) or "").strip()
    return Path(raw) if raw else _DEFAULT_DB


def reset_access_lifecycle_cache() -> None:
    get_access_lifecycle_connection.cache_clear()


@lru_cache(maxsize=1)
def get_access_lifecycle_connection() -> sqlite3.Connection:
    path = resolve_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with _lock:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    migrate_access_lifecycle_schema(conn)
    return conn


def migrate_access_lifecycle_schema(conn: sqlite3.Connection | None = None) -> None:
    db = conn or get_access_lifecycle_connection()
    with _lock:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS medx_access_grant_revision (
                grant_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                grant_kind TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                site_id TEXT NOT NULL,
                subject_actor_id TEXT NOT NULL,
                patient_scope_json TEXT NOT NULL,
                source_categories_json TEXT NOT NULL,
                allowed_purpose TEXT NOT NULL,
                permitted_actions_json TEXT NOT NULL,
                issuer_actor_id TEXT NOT NULL,
                effective_from TEXT NOT NULL,
                effective_until TEXT,
                status TEXT NOT NULL,
                decision_basis_json TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                supersedes_revision INTEGER,
                PRIMARY KEY (grant_id, revision)
            );

            CREATE INDEX IF NOT EXISTS idx_medx_access_grant_subject
                ON medx_access_grant_revision (tenant_id, subject_actor_id, status);

            CREATE TABLE IF NOT EXISTS medx_access_decision (
                decision_id TEXT PRIMARY KEY,
                grant_id TEXT,
                grant_revision INTEGER,
                tenant_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                surface TEXT NOT NULL,
                allowed INTEGER NOT NULL,
                reason_codes_json TEXT NOT NULL,
                decision_basis_json TEXT NOT NULL,
                evaluated_at TEXT NOT NULL,
                policy_version TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_medx_access_decision_actor
                ON medx_access_decision (tenant_id, evaluated_at DESC);

            CREATE TABLE IF NOT EXISTS medx_patient_consent_grant (
                grant_id TEXT PRIMARY KEY,
                patient_ref TEXT NOT NULL,
                grantee_type TEXT NOT NULL,
                grantee_ref TEXT NOT NULL,
                categories_json TEXT NOT NULL,
                purposes_json TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                valid_to TEXT,
                status TEXT NOT NULL,
                revoked_at TEXT,
                recorded_at TEXT NOT NULL,
                issuer_patient_actor_id TEXT NOT NULL DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_medx_patient_consent_patient
                ON medx_patient_consent_grant (patient_ref, status);

            CREATE TABLE IF NOT EXISTS medx_consent_access_log (
                entry_id TEXT PRIMARY KEY,
                patient_ref TEXT NOT NULL,
                accessor_actor_id TEXT NOT NULL,
                category TEXT NOT NULL,
                purpose TEXT NOT NULL,
                grant_id TEXT,
                occurred_at TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT 'permitted_access'
            );

            CREATE INDEX IF NOT EXISTS idx_medx_consent_access_log_patient
                ON medx_consent_access_log (patient_ref, occurred_at DESC);

            CREATE TABLE IF NOT EXISTS medx_platform_audit (
                audit_id TEXT PRIMARY KEY,
                domain TEXT NOT NULL,
                event TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                row_hash TEXT NOT NULL
            );
            """
        )