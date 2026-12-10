"""MEDX schema migrations — preserve evidence, tasks, and review rows across revisions."""

from __future__ import annotations

import json
import sqlite3
from typing import Callable, Dict, List, Tuple

CURRENT_SCHEMA_VERSION = 5

MigrationFn = Callable[[sqlite3.Connection], None]


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Expand v1 deliveries into full checkpoint schema without dropping prior rows."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS source_heads (
            tenant_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            opaque_revision TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            learned_at TEXT NOT NULL,
            PRIMARY KEY (tenant_id, source_id)
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS findings (
            finding_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            source_revision_key TEXT NOT NULL,
            external_id TEXT NOT NULL,
            display_summary TEXT NOT NULL,
            restricted INTEGER NOT NULL DEFAULT 0,
            producer_id TEXT,
            payload_json TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_findings_tenant_external
        ON findings(tenant_id, external_id);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS amendment_impacts (
            impact_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            logical_key TEXT NOT NULL,
            source_revision_key TEXT NOT NULL,
            learned_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_impact_logical_revision
        ON amendment_impacts(tenant_id, logical_key, source_revision_key);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS follow_up_tasks (
            task_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            logical_key TEXT NOT NULL,
            state TEXT NOT NULL,
            owner_actor_id TEXT,
            closure_revision_key TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_tasks_tenant_logical
        ON follow_up_tasks(tenant_id, logical_key);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS task_reviews (
            review_id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            verdict TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS producer_submissions (
            submission_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            contract_json TEXT NOT NULL,
            validated_at TEXT NOT NULL
        );
        """
    )
    # v1 deliveries may lack revision_seq / learned_at columns.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(deliveries);").fetchall()}
    if "revision_seq" not in columns:
        conn.execute("ALTER TABLE deliveries ADD COLUMN revision_seq INTEGER;")
    if "learned_at" not in columns:
        conn.execute("ALTER TABLE deliveries ADD COLUMN learned_at TEXT;")
    if "rejection_reason" not in columns:
        conn.execute("ALTER TABLE deliveries ADD COLUMN rejection_reason TEXT;")
    if "patient_id" not in columns:
        conn.execute("ALTER TABLE deliveries ADD COLUMN patient_id TEXT;")


def _apply_v1_bootstrap(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS deliveries (
            tenant_id TEXT NOT NULL,
            delivery_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            opaque_revision TEXT NOT NULL,
            content_sha256 TEXT NOT NULL,
            bundle_json TEXT NOT NULL,
            received_at TEXT NOT NULL,
            status TEXT NOT NULL,
            PRIMARY KEY (tenant_id, delivery_id)
        );
        """
    )


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    """Specialist task router — durable runs, audit decisions, validated proposals."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS evidence_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            revoked_at TEXT,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_evidence_snapshots_tenant_patient
        ON evidence_snapshots(tenant_id, patient_id);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS specialist_task_runs (
            run_id TEXT PRIMARY KEY,
            request_fingerprint TEXT NOT NULL UNIQUE,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            snapshot_id TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            status TEXT NOT NULL,
            outcome TEXT,
            proposal_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS specialist_route_decisions (
            decision_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            decision_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_specialist_decisions_run
        ON specialist_route_decisions(run_id, created_at);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS specialist_proposals (
            proposal_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            contract_json TEXT NOT NULL,
            stored_at TEXT NOT NULL
        );
        """
    )


def _migrate_v3_to_v4(conn: sqlite3.Connection) -> None:
    """Producer evidence snapshots, arbitration workflow tables, and submission audit columns."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS producer_evidence_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            bounded_task TEXT NOT NULL,
            purpose TEXT NOT NULL,
            committed_revision_key TEXT NOT NULL,
            snapshot_version TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            issued_at TEXT NOT NULL,
            anchors_json TEXT NOT NULL,
            invalidated_at TEXT
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_producer_evidence_snapshots_tenant
        ON producer_evidence_snapshots(tenant_id, patient_id, issued_at);
        """
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(producer_submissions);").fetchall()}
    if "status" not in columns:
        conn.execute("ALTER TABLE producer_submissions ADD COLUMN status TEXT;")
    if "rejection_reasons_json" not in columns:
        conn.execute("ALTER TABLE producer_submissions ADD COLUMN rejection_reasons_json TEXT;")
    if "snapshot_id" not in columns:
        conn.execute("ALTER TABLE producer_submissions ADD COLUMN snapshot_id TEXT;")
    if "dedupe_key" not in columns:
        conn.execute("ALTER TABLE producer_submissions ADD COLUMN dedupe_key TEXT;")
    conn.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_producer_submission_dedupe
        ON producer_submissions(tenant_id, snapshot_id, dedupe_key)
        WHERE snapshot_id IS NOT NULL AND dedupe_key IS NOT NULL;
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS arbitration_batches (
            batch_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            checkpoint TEXT NOT NULL,
            snapshot_keys_json TEXT NOT NULL,
            task_subjects_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS specialist_validated_outputs (
            output_id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            producer_id TEXT NOT NULL,
            producer_version TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_validated_outputs_batch
        ON specialist_validated_outputs(batch_id);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS arbitration_comparisons (
            comparison_id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(batch_id, comparison_id)
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_arbitration_patient_status
        ON arbitration_comparisons(tenant_id, patient_id, status);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS arbitration_records (
            record_id TEXT PRIMARY KEY,
            comparison_id TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            authorized_by TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            authorized_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS arbitration_reconsideration (
            flag_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            source_revision_key TEXT NOT NULL,
            comparison_id TEXT,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_reconsideration_source
        ON arbitration_reconsideration(tenant_id, source_revision_key);
        """
    )


def _migrate_v4_to_v5(conn: sqlite3.Connection) -> None:
    """Model gateway audit trail and per-tenant provider spend tracking."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS model_gateway_decisions (
            request_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            data_class TEXT NOT NULL,
            strategy TEXT NOT NULL,
            status TEXT NOT NULL,
            decision_json TEXT NOT NULL,
            response_json TEXT,
            created_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_model_gateway_decisions_tenant
        ON model_gateway_decisions(tenant_id, created_at);
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS model_gateway_provider_spend (
            tenant_id TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            month_key TEXT NOT NULL,
            spend_usd REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, provider_id, month_key)
        );
        """
    )


MIGRATIONS: Dict[int, MigrationFn] = {
    1: _apply_v1_bootstrap,
    2: _migrate_v1_to_v2,
    3: _migrate_v2_to_v3,
    4: _migrate_v3_to_v4,
    5: _migrate_v4_to_v5,
}


def run_migrations(conn: sqlite3.Connection) -> int:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER NOT NULL
        );
        """
    )
    row = conn.execute("SELECT version FROM schema_version LIMIT 1;").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_version(version) VALUES (0);")
        version = 0
    else:
        version = int(row[0])

    while version < CURRENT_SCHEMA_VERSION:
        nxt = version + 1
        fn = MIGRATIONS.get(nxt)
        if fn is None:
            raise RuntimeError(f"missing migration for schema version {nxt}")
        fn(conn)
        conn.execute("UPDATE schema_version SET version = ?;", (nxt,))
        version = nxt
    return version


def export_preservation_snapshot(conn: sqlite3.Connection) -> Dict[str, List[dict]]:
    """Serialize rows used by migration regression tests."""
    tables = (
        "deliveries",
        "source_heads",
        "findings",
        "amendment_impacts",
        "follow_up_tasks",
        "task_reviews",
        "producer_submissions",
        "evidence_snapshots",
        "producer_evidence_snapshots",
        "specialist_task_runs",
        "specialist_route_decisions",
        "specialist_proposals",
        "arbitration_batches",
        "specialist_validated_outputs",
        "arbitration_comparisons",
        "arbitration_records",
        "arbitration_reconsideration",
        "model_gateway_decisions",
        "model_gateway_provider_spend",
    )
    out: Dict[str, List[dict]] = {}
    for table in tables:
        try:
            cursor = conn.execute(f'SELECT * FROM "{table}";')
            cols = [d[0] for d in cursor.description or []]
            out[table] = [dict(zip(cols, row)) for row in cursor.fetchall()]
        except sqlite3.OperationalError:
            out[table] = []
    return out