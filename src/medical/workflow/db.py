"""MEDX workflow SQLite connection — demo DB path is explicit via S3M_MEDX_DEMO_DB."""

from __future__ import annotations

import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from threading import RLock

_DEFAULT_DEMO_DB = Path("data/medx_demo/workflow.sqlite3")
_ENV_DEMO_DB = "S3M_MEDX_DEMO_DB"

_lock = RLock()


def medx_demo_db_path() -> Path:
    raw = (os.environ.get(_ENV_DEMO_DB) or "").strip()
    return Path(raw) if raw else _DEFAULT_DEMO_DB


def reset_connection_cache() -> None:
    get_medx_workflow_connection.cache_clear()


@lru_cache(maxsize=1)
def get_medx_workflow_connection() -> sqlite3.Connection:
    path = medx_demo_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    with _lock:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def migrate_schema(conn: sqlite3.Connection | None = None) -> None:
    """Create MEDX workflow tables if missing (tactical audit trail, not clinical record of truth)."""
    db = conn or get_medx_workflow_connection()
    with _lock:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS medx_actor (
                actor_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                role_label TEXT NOT NULL,
                tenant_id TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS medx_patient (
                patient_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                synthetic_seed INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS medx_record (
                record_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL REFERENCES medx_patient(patient_id),
                record_type TEXT NOT NULL,
                title TEXT NOT NULL,
                body_text TEXT NOT NULL,
                event_time TEXT NOT NULL,
                receipt_time TEXT NOT NULL,
                source_system TEXT NOT NULL,
                source_history_json TEXT NOT NULL DEFAULT '[]',
                FOREIGN KEY (patient_id) REFERENCES medx_patient(patient_id)
            );

            CREATE TABLE IF NOT EXISTS medx_finding (
                finding_id TEXT PRIMARY KEY,
                record_id TEXT NOT NULL REFERENCES medx_record(record_id),
                label TEXT NOT NULL,
                cited_text TEXT NOT NULL,
                span_start INTEGER NOT NULL,
                span_end INTEGER NOT NULL,
                FOREIGN KEY (record_id) REFERENCES medx_record(record_id)
            );

            CREATE TABLE IF NOT EXISTS medx_clinical_review (
                review_id TEXT PRIMARY KEY,
                record_id TEXT NOT NULL REFERENCES medx_record(record_id),
                reviewer_actor_id TEXT NOT NULL,
                reviewed_at TEXT NOT NULL,
                outcome TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS medx_amendment (
                amendment_id TEXT PRIMARY KEY,
                record_id TEXT NOT NULL REFERENCES medx_record(record_id),
                actor_id TEXT NOT NULL,
                received_at TEXT NOT NULL,
                prior_body TEXT NOT NULL,
                new_body TEXT NOT NULL,
                material INTEGER NOT NULL,
                fingerprint TEXT NOT NULL,
                intake_kind TEXT NOT NULL,
                UNIQUE(record_id, fingerprint)
            );

            CREATE TABLE IF NOT EXISTS medx_impact (
                impact_id TEXT PRIMARY KEY,
                amendment_id TEXT NOT NULL UNIQUE REFERENCES medx_amendment(amendment_id),
                obligation_key TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                effective_at TEXT NOT NULL,
                superseded_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_medx_impact_obligation
                ON medx_impact(patient_id, obligation_key, superseded_at);

            CREATE TABLE IF NOT EXISTS medx_follow_up_task (
                task_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                obligation_key TEXT NOT NULL,
                status TEXT NOT NULL,
                owner_actor_id TEXT NOT NULL,
                due_at TEXT NOT NULL,
                reopen_reason TEXT,
                closure_requirements_json TEXT NOT NULL DEFAULT '[]',
                acknowledged_at TEXT,
                acknowledged_by TEXT,
                closed_at TEXT,
                closing_record_id TEXT,
                closing_review_id TEXT,
                prior_review_id TEXT,
                UNIQUE(patient_id, obligation_key)
            );

            CREATE TABLE IF NOT EXISTS medx_task_event (
                event_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES medx_follow_up_task(task_id),
                event_type TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                at_time TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS medx_verified_patient_binding (
                binding_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                actor_id TEXT NOT NULL UNIQUE,
                patient_id TEXT NOT NULL,
                verified_at TEXT NOT NULL,
                synthetic_label TEXT NOT NULL,
                FOREIGN KEY (patient_id) REFERENCES medx_patient(patient_id)
            );

            CREATE TABLE IF NOT EXISTS patient_contribution (
                contribution_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                contribution_type TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (patient_id) REFERENCES medx_patient(patient_id)
            );

            CREATE TABLE IF NOT EXISTS patient_contribution_revision (
                revision_id TEXT PRIMARY KEY,
                contribution_id TEXT NOT NULL REFERENCES patient_contribution(contribution_id),
                tenant_id TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                revision_number INTEGER NOT NULL,
                client_request_id TEXT NOT NULL,
                contribution_type TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                submitted_at TEXT NOT NULL,
                stated_source TEXT NOT NULL,
                device_label TEXT,
                payload_json TEXT NOT NULL,
                submission_status TEXT NOT NULL,
                review_status TEXT NOT NULL,
                targets_contribution_id TEXT,
                pet_revision_id TEXT,
                validation_errors_json TEXT NOT NULL DEFAULT '[]',
                UNIQUE (tenant_id, actor_id, client_request_id),
                UNIQUE (contribution_id, revision_number),
                FOREIGN KEY (patient_id) REFERENCES medx_patient(patient_id)
            );

            CREATE INDEX IF NOT EXISTS idx_pcr_patient_submitted
                ON patient_contribution_revision(patient_id, submitted_at DESC);

            CREATE TABLE IF NOT EXISTS patient_contribution_review (
                review_id TEXT PRIMARY KEY,
                revision_id TEXT NOT NULL REFERENCES patient_contribution_revision(revision_id),
                tenant_id TEXT NOT NULL,
                clinician_actor_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                reviewed_at TEXT NOT NULL,
                verify_for_calculation INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        db.commit()