"""SQLite persistence for genomic reinterpretation watch — MEDX demo workflow DB."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def ensure_genomics_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    migrate_schema()
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_genomics_lab_finding (
            lab_finding_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            lab_report_record_id TEXT NOT NULL,
            variant_key TEXT NOT NULL,
            gene_symbol TEXT NOT NULL,
            lab_classification TEXT NOT NULL,
            lab_report_excerpt TEXT NOT NULL,
            reported_at TEXT NOT NULL,
            source_system TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_release_receipt (
            receipt_id TEXT PRIMARY KEY,
            source_id TEXT NOT NULL,
            release_version TEXT NOT NULL,
            content_digest_sha256 TEXT NOT NULL,
            effective_date TEXT NOT NULL,
            receipt_date TEXT NOT NULL,
            fixture_path TEXT NOT NULL,
            fixture_bytes_sha256 TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            ingested_at TEXT NOT NULL,
            UNIQUE(source_id, release_version, content_digest_sha256)
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_watch_outcome (
            outcome_id TEXT PRIMARY KEY,
            receipt_id TEXT NOT NULL,
            variant_key TEXT NOT NULL,
            outcome_kind TEXT NOT NULL,
            rule_id TEXT NOT NULL,
            patient_id TEXT,
            lab_finding_id TEXT,
            match_reason TEXT NOT NULL,
            what_changed TEXT NOT NULL,
            prior_evidence_version TEXT,
            current_evidence_version TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_watch_dedup (
            dedup_key TEXT PRIMARY KEY,
            review_item_id TEXT,
            outcome_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_mapping_review (
            mapping_review_id TEXT PRIMARY KEY,
            receipt_id TEXT NOT NULL,
            variant_key TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(receipt_id, variant_key)
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_review_item (
            review_item_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            lab_finding_id TEXT NOT NULL,
            outcome_kind TEXT NOT NULL,
            rule_id TEXT NOT NULL,
            receipt_id TEXT NOT NULL,
            accountable_owner_id TEXT NOT NULL,
            status TEXT NOT NULL,
            obligation_key TEXT NOT NULL,
            follow_up_task_id TEXT,
            lab_report_record_id TEXT NOT NULL,
            prior_review_id TEXT,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(patient_id, lab_finding_id, outcome_kind, rule_id, receipt_id)
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_review_audit (
            audit_id TEXT PRIMARY KEY,
            review_item_id TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            action TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            interpretation_json TEXT,
            recorded_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_genomics_review_patient
            ON medx_genomics_review_item(patient_id, status);
        CREATE INDEX IF NOT EXISTS idx_genomics_receipt_source
            ON medx_genomics_release_receipt(source_id, release_version);

        CREATE TABLE IF NOT EXISTS medx_genomics_vrs_identity (
            vrs_id TEXT PRIMARY KEY,
            canonical_hgvs TEXT NOT NULL,
            transcript_id TEXT NOT NULL,
            genome_build TEXT NOT NULL,
            liftover_json TEXT,
            normalize_backend TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_genomics_vrs_classification (
            snapshot_id TEXT PRIMARY KEY,
            vrs_id TEXT NOT NULL,
            classification TEXT NOT NULL,
            source_id TEXT NOT NULL,
            release_version TEXT NOT NULL,
            receipt_id TEXT NOT NULL,
            variant_key TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_genomics_vrs_classification
            ON medx_genomics_vrs_classification(vrs_id, recorded_at DESC);

        CREATE TABLE IF NOT EXISTS medx_genomics_reinterpretation_event (
            event_id TEXT PRIMARY KEY,
            vrs_id TEXT NOT NULL,
            old_classification TEXT,
            new_classification TEXT NOT NULL,
            source_id TEXT NOT NULL,
            release_version TEXT NOT NULL,
            receipt_id TEXT NOT NULL,
            variant_key TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            review_required INTEGER NOT NULL DEFAULT 1,
            recorded_at TEXT NOT NULL,
            UNIQUE (vrs_id, new_classification, release_version)
        );
        """
    )
    db.commit()


def upsert_lab_finding(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO medx_genomics_lab_finding
        (lab_finding_id, patient_id, lab_report_record_id, variant_key, gene_symbol,
         lab_classification, lab_report_excerpt, reported_at, source_system)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(lab_finding_id) DO UPDATE SET
          lab_classification=excluded.lab_classification,
          lab_report_excerpt=excluded.lab_report_excerpt
        """,
        (
            row["lab_finding_id"],
            row["patient_id"],
            row["lab_report_record_id"],
            row["variant_key"],
            row["gene_symbol"],
            row["lab_classification"],
            row["lab_report_excerpt"],
            row["reported_at"],
            row["source_system"],
        ),
    )


def fetch_lab_findings(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for r in conn.execute("SELECT * FROM medx_genomics_lab_finding"):
        out[str(r["lab_finding_id"])] = dict(r)
    return out


def get_receipt_by_triplet(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    release_version: str,
    content_digest: str,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT * FROM medx_genomics_release_receipt
        WHERE source_id = ? AND release_version = ? AND content_digest_sha256 = ?
        """,
        (source_id, release_version, content_digest),
    ).fetchone()
    return dict(row) if row else None


def insert_receipt(conn: sqlite3.Connection, row: Dict[str, Any]) -> str:
    receipt_id = row.get("receipt_id") or str(uuid4())
    conn.execute(
        """
        INSERT INTO medx_genomics_release_receipt
        (receipt_id, source_id, release_version, content_digest_sha256, effective_date,
         receipt_date, fixture_path, fixture_bytes_sha256, payload_json, ingested_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            row["source_id"],
            row["release_version"],
            row["content_digest_sha256"],
            row["effective_date"],
            row["receipt_date"],
            row["fixture_path"],
            row["fixture_bytes_sha256"],
            row["payload_json"],
            row["ingested_at"],
        ),
    )
    return receipt_id


def latest_curated_for_variant(conn: sqlite3.Connection, variant_key: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT o.*, r.release_version, r.content_digest_sha256, r.source_id
        FROM medx_genomics_watch_outcome o
        JOIN medx_genomics_release_receipt r ON r.receipt_id = o.receipt_id
        WHERE o.variant_key = ? AND o.outcome_kind != 'ambiguous_mapping'
        ORDER BY r.effective_date DESC, r.receipt_date DESC
        LIMIT 1
        """,
        (variant_key,),
    ).fetchone()
    return dict(row) if row else None


def prior_context_for_variant(conn: sqlite3.Connection, variant_key: str) -> Optional[Dict[str, Any]]:
    payload_row = conn.execute(
        """
        SELECT o.payload_json, r.source_id, r.release_version, r.content_digest_sha256
        FROM medx_genomics_watch_outcome o
        JOIN medx_genomics_release_receipt r ON r.receipt_id = o.receipt_id
        WHERE o.variant_key = ?
        ORDER BY r.effective_date DESC, r.receipt_date DESC
        LIMIT 1
        """,
        (variant_key,),
    ).fetchone()
    return dict(payload_row) if payload_row else None


def dedup_exists(conn: sqlite3.Connection, dedup_key: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM medx_genomics_watch_dedup WHERE dedup_key = ? LIMIT 1",
        (dedup_key,),
    ).fetchone()
    return row is not None


def insert_dedup(conn: sqlite3.Connection, *, dedup_key: str, outcome_id: str, review_item_id: Optional[str]) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO medx_genomics_watch_dedup (dedup_key, review_item_id, outcome_id, created_at)
        VALUES (?, ?, ?, datetime('now'))
        """,
        (dedup_key, review_item_id, outcome_id),
    )


def insert_outcome(conn: sqlite3.Connection, row: Dict[str, Any]) -> str:
    oid = row.get("outcome_id") or str(uuid4())
    conn.execute(
        """
        INSERT INTO medx_genomics_watch_outcome
        (outcome_id, receipt_id, variant_key, outcome_kind, rule_id, patient_id, lab_finding_id,
         match_reason, what_changed, prior_evidence_version, current_evidence_version, payload_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            oid,
            row["receipt_id"],
            row["variant_key"],
            row["outcome_kind"],
            row["rule_id"],
            row.get("patient_id"),
            row.get("lab_finding_id"),
            row["match_reason"],
            row["what_changed"],
            row.get("prior_evidence_version"),
            row["current_evidence_version"],
            json.dumps(row.get("payload") or {}, sort_keys=True),
            row["created_at"],
        ),
    )
    return oid


def get_review_item_by_unique(
    conn: sqlite3.Connection,
    *,
    patient_id: str,
    lab_finding_id: str,
    outcome_kind: str,
    rule_id: str,
    receipt_id: str,
) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT * FROM medx_genomics_review_item
        WHERE patient_id = ? AND lab_finding_id = ? AND outcome_kind = ?
          AND rule_id = ? AND receipt_id = ?
        """,
        (patient_id, lab_finding_id, outcome_kind, rule_id, receipt_id),
    ).fetchone()
    return dict(row) if row else None


def insert_review_item(conn: sqlite3.Connection, row: Dict[str, Any]) -> str:
    rid = row.get("review_item_id") or str(uuid4())
    conn.execute(
        """
        INSERT INTO medx_genomics_review_item
        (review_item_id, patient_id, lab_finding_id, outcome_kind, rule_id, receipt_id,
         accountable_owner_id, status, obligation_key, follow_up_task_id, lab_report_record_id,
         prior_review_id, payload_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rid,
            row["patient_id"],
            row["lab_finding_id"],
            row["outcome_kind"],
            row["rule_id"],
            row["receipt_id"],
            row["accountable_owner_id"],
            row["status"],
            row["obligation_key"],
            row.get("follow_up_task_id"),
            row["lab_report_record_id"],
            row.get("prior_review_id"),
            json.dumps(row.get("payload") or {}, sort_keys=True),
            row["created_at"],
            row["updated_at"],
        ),
    )
    return rid


def insert_mapping_review(conn: sqlite3.Connection, row: Dict[str, Any]) -> str:
    mid = row.get("mapping_review_id") or str(uuid4())
    conn.execute(
        """
        INSERT OR IGNORE INTO medx_genomics_mapping_review
        (mapping_review_id, receipt_id, variant_key, status, payload_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            mid,
            row["receipt_id"],
            row["variant_key"],
            row["status"],
            json.dumps(row.get("payload") or {}, sort_keys=True),
            row["created_at"],
        ),
    )
    return mid


def insert_audit(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO medx_genomics_review_audit
        (audit_id, review_item_id, actor_id, action, notes, interpretation_json, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row.get("audit_id") or str(uuid4()),
            row["review_item_id"],
            row["actor_id"],
            row["action"],
            row.get("notes") or "",
            json.dumps(row.get("interpretation_json")) if row.get("interpretation_json") is not None else None,
            row["recorded_at"],
        ),
    )


def list_review_items_for_patient(conn: sqlite3.Connection, patient_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM medx_genomics_review_item WHERE patient_id = ? ORDER BY created_at",
        (patient_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def queue_counts(
    conn: sqlite3.Connection,
    *,
    allowed_patient_ids: Optional[List[str]] = None,
) -> Dict[str, int]:
    clauses = ["status = 'open'"]
    params: List[Any] = []
    if allowed_patient_ids is not None:
        if not allowed_patient_ids:
            return {"open_genetics_reviews": 0}
        placeholders = ",".join("?" for _ in allowed_patient_ids)
        clauses.append(f"patient_id IN ({placeholders})")
        params.extend(allowed_patient_ids)
    where = " AND ".join(clauses)
    row = conn.execute(
        f"SELECT COUNT(*) AS c FROM medx_genomics_review_item WHERE {where}",
        params,
    ).fetchone()
    return {"open_genetics_reviews": int(row["c"]) if row else 0}


def fetch_review_item(conn: sqlite3.Connection, review_item_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM medx_genomics_review_item WHERE review_item_id = ?",
        (review_item_id,),
    ).fetchone()
    return dict(row) if row else None


def next_reinterpretation_event_id() -> str:
    return f"vrs-ev-{uuid4().hex[:12]}"


def upsert_vrs_identity(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO medx_genomics_vrs_identity
        (vrs_id, canonical_hgvs, transcript_id, genome_build, liftover_json, normalize_backend, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(vrs_id) DO UPDATE SET
          canonical_hgvs = excluded.canonical_hgvs,
          transcript_id = excluded.transcript_id,
          genome_build = excluded.genome_build,
          liftover_json = COALESCE(excluded.liftover_json, medx_genomics_vrs_identity.liftover_json),
          normalize_backend = excluded.normalize_backend,
          updated_at = excluded.updated_at
        """,
        (
            row["vrs_id"],
            row["canonical_hgvs"],
            row["transcript_id"],
            row["genome_build"],
            row.get("liftover_json"),
            row["normalize_backend"],
            row["updated_at"],
        ),
    )


def insert_classification_snapshot(conn: sqlite3.Connection, row: Dict[str, Any]) -> str:
    sid = row.get("snapshot_id") or str(uuid4())
    conn.execute(
        """
        INSERT INTO medx_genomics_vrs_classification
        (snapshot_id, vrs_id, classification, source_id, release_version, receipt_id, variant_key, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            row["vrs_id"],
            row["classification"],
            row["source_id"],
            row["release_version"],
            row["receipt_id"],
            row["variant_key"],
            row["recorded_at"],
        ),
    )
    return sid


def latest_classification_for_vrs(conn: sqlite3.Connection, vrs_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT * FROM medx_genomics_vrs_classification
        WHERE vrs_id = ?
        ORDER BY recorded_at DESC
        LIMIT 1
        """,
        (vrs_id,),
    ).fetchone()
    return dict(row) if row else None


def reinterpretation_event_exists(
    conn: sqlite3.Connection,
    *,
    vrs_id: str,
    new_classification: str,
    release_version: str,
) -> bool:
    row = conn.execute(
        """
        SELECT 1 FROM medx_genomics_reinterpretation_event
        WHERE vrs_id = ? AND new_classification = ? AND release_version = ?
        LIMIT 1
        """,
        (vrs_id, new_classification, release_version),
    ).fetchone()
    return row is not None


def insert_reinterpretation_event(
    conn: sqlite3.Connection,
    payload: Dict[str, Any],
    *,
    event_id: str,
    recorded_at: str,
) -> str:
    conn.execute(
        """
        INSERT OR IGNORE INTO medx_genomics_reinterpretation_event
        (event_id, vrs_id, old_classification, new_classification, source_id, release_version,
         receipt_id, variant_key, payload_json, review_required, recorded_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            payload["variant"],
            payload.get("old"),
            payload["new"],
            payload["source_id"],
            payload["release_version"],
            payload["receipt_id"],
            payload["variant_key"],
            json.dumps(payload, sort_keys=True),
            1 if payload.get("review_required", True) else 0,
            recorded_at,
        ),
    )
    return event_id


def list_reinterpretation_events_for_receipt(conn: sqlite3.Connection, receipt_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM medx_genomics_reinterpretation_event
        WHERE receipt_id = ?
        ORDER BY recorded_at
        """,
        (receipt_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_audit_for_item(conn: sqlite3.Connection, review_item_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM medx_genomics_review_audit WHERE review_item_id = ? ORDER BY recorded_at",
        (review_item_id,),
    ).fetchall()
    return [dict(r) for r in rows]
