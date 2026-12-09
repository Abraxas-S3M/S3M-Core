"""SQLite accessors for synthetic imaging entities — shares MEDX demo workflow DB."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

from src.medical.imaging.identity import source_scoped_key
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def _migrate_imaging_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_imaging_study (
            study_key TEXT PRIMARY KEY,
            source_system TEXT NOT NULL,
            local_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            acquisition_time TEXT NOT NULL,
            modality TEXT NOT NULL,
            version INTEGER NOT NULL,
            patient_binding_verified INTEGER NOT NULL,
            fhir_imaging_study_id TEXT,
            label TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_series (
            series_key TEXT PRIMARY KEY,
            study_key TEXT NOT NULL,
            source_system TEXT NOT NULL,
            local_id TEXT NOT NULL,
            series_number INTEGER NOT NULL,
            modality TEXT NOT NULL,
            version INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_instance (
            instance_key TEXT PRIMARY KEY,
            series_key TEXT NOT NULL,
            study_key TEXT NOT NULL,
            source_system TEXT NOT NULL,
            local_id TEXT NOT NULL,
            sop_instance_uid TEXT NOT NULL,
            version INTEGER NOT NULL,
            media_relative_path TEXT,
            thumbnail_relative_path TEXT,
            media_available INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_report_revision (
            revision_id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL,
            revision_number INTEGER NOT NULL,
            study_key TEXT NOT NULL,
            series_key TEXT,
            instance_key TEXT,
            body_text TEXT NOT NULL,
            committed_at TEXT NOT NULL,
            superseded_by TEXT
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_annotation (
            annotation_id TEXT PRIMARY KEY,
            instance_key TEXT NOT NULL,
            version INTEGER NOT NULL,
            author_actor_id TEXT NOT NULL,
            label TEXT NOT NULL,
            coordinates_json TEXT NOT NULL,
            committed_at TEXT NOT NULL,
            superseded_by TEXT,
            pinned_for_review_id TEXT
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_interpretation (
            interpretation_id TEXT PRIMARY KEY,
            study_key TEXT NOT NULL,
            author_actor_id TEXT NOT NULL,
            body_text TEXT NOT NULL,
            version INTEGER NOT NULL,
            committed_at TEXT NOT NULL,
            report_revision_id TEXT
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_fhir_binding (
            binding_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            fhir_id TEXT NOT NULL,
            fhir_version_id TEXT,
            local_entity_key TEXT NOT NULL,
            source_system TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_evidence_checkpoint (
            checkpoint_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            study_key TEXT NOT NULL,
            report_revision_id TEXT NOT NULL,
            cited_text TEXT NOT NULL,
            span_start INTEGER NOT NULL,
            span_end INTEGER NOT NULL,
            finding_id TEXT NOT NULL,
            evidence_seq INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS medx_imaging_review_pin (
            pin_id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL,
            report_revision_id TEXT NOT NULL,
            study_version INTEGER NOT NULL,
            annotation_version INTEGER,
            instance_version INTEGER,
            reviewed_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


def ensure_imaging_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    migrate_schema(conn)
    _migrate_imaging_schema(conn or get_medx_workflow_connection())


def upsert_study(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO medx_imaging_study
        (study_key, source_system, local_id, patient_id, acquisition_time, modality,
         version, patient_binding_verified, fhir_imaging_study_id, label)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            row["study_key"],
            row["source_system"],
            row["local_id"],
            row["patient_id"],
            row["acquisition_time"],
            row["modality"],
            int(row["version"]),
            1 if row.get("patient_binding_verified") else 0,
            row.get("fhir_imaging_study_id"),
            row.get("label", ""),
        ),
    )


def fetch_study(conn: sqlite3.Connection, study_key: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM medx_imaging_study WHERE study_key = ?", (study_key,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["patient_binding_verified"] = bool(d.get("patient_binding_verified"))
    return d


def list_studies_for_patient(conn: sqlite3.Connection, patient_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM medx_imaging_study WHERE patient_id = ? ORDER BY acquisition_time",
        (patient_id,),
    ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["patient_binding_verified"] = bool(d.get("patient_binding_verified"))
        out.append(d)
    return out


def fetch_instance(conn: sqlite3.Connection, instance_key: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM medx_imaging_instance WHERE instance_key = ?", (instance_key,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["media_available"] = bool(d.get("media_available"))
    return d


def list_instances_for_study(conn: sqlite3.Connection, study_key: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM medx_imaging_instance WHERE study_key = ? ORDER BY local_id",
        (study_key,),
    ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["media_available"] = bool(d.get("media_available"))
        out.append(d)
    return out


def fetch_report_revision(conn: sqlite3.Connection, revision_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM medx_imaging_report_revision WHERE revision_id = ?", (revision_id,)
    ).fetchone()
    return dict(row) if row else None


def list_report_revisions_for_record(conn: sqlite3.Connection, record_id: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM medx_imaging_report_revision
        WHERE record_id = ? ORDER BY revision_number
        """,
        (record_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_checkpoint(conn: sqlite3.Connection, checkpoint_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM medx_imaging_evidence_checkpoint WHERE checkpoint_id = ?",
        (checkpoint_id,),
    ).fetchone()
    return dict(row) if row else None


def list_annotations_for_instance(conn: sqlite3.Connection, instance_key: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM medx_imaging_annotation
        WHERE instance_key = ? ORDER BY version
        """,
        (instance_key,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_observations_near_study(
    conn: sqlite3.Connection, *, patient_id: str, study_acquisition_time: str, window_days: int = 45
) -> List[Dict[str, Any]]:
    """Nearby medx_record rows for multimodal context (synthetic workflow timeline)."""
    rows = conn.execute(
        """
        SELECT record_id, record_type, title, event_time, body_text
        FROM medx_record WHERE patient_id = ?
        ORDER BY event_time
        """,
        (patient_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_fhir_bindings(conn: sqlite3.Connection, local_entity_key: str) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM medx_imaging_fhir_binding WHERE local_entity_key = ?",
        (local_entity_key,),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_review_pin(conn: sqlite3.Connection, pin_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM medx_imaging_review_pin WHERE pin_id = ?", (pin_id,)).fetchone()
    return dict(row) if row else None


def study_key_for(source_system: str, local_id: str) -> str:
    return source_scoped_key(source_system, local_id)