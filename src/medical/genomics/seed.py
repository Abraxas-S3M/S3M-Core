"""Seed synthetic genomics patients, lab reports, and prior clinician reviews."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from src.medical.genomics.constants import (
    DEMO_GENETICS_SOURCE,
    FINDING_FBN1_SECONDARY,
    FINDING_PAH_PRIMARY,
    LAB_RECORD_PRIMARY,
    LAB_RECORD_SECONDARY,
    PATIENT_GENOMICS_PRIMARY,
    PATIENT_GENOMICS_SECONDARY,
    PRIOR_REVIEW_PRIMARY_ID,
    PRIOR_REVIEW_SECONDARY_ID,
)
from src.medical.genomics import store as genomics_store


def _utc_iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def seed_genomics_demo_case(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Insert two synthetic patients with germline lab reports and prior reviews."""
    genomics_store.ensure_genomics_schema(conn)
    now = datetime(2026, 2, 10, 9, 0, tzinfo=timezone.utc)
    reviewed = datetime(2026, 2, 12, 14, 0, tzinfo=timezone.utc)

    for patient_id, display in (
        (PATIENT_GENOMICS_PRIMARY, "SYNTHETIC — Genomics Primary"),
        (PATIENT_GENOMICS_SECONDARY, "SYNTHETIC — Genomics Secondary"),
    ):
        conn.execute(
            """
            INSERT OR IGNORE INTO medx_patient (patient_id, display_name, synthetic_seed)
            VALUES (?, ?, 99022)
            """,
            (patient_id, display),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO medx_actor (actor_id, display_name, role_label, tenant_id)
            VALUES ('care-team-genetics', 'SYNTHETIC Genetics Counselor', 'genetics', 'synthetic-tenant-a')
            """,
        )

    primary_body = (
        "SYNTHETIC germline sequencing report — patient primary.\n"
        "NM_000277.2:c.1319G>A (PAH): classified as likely pathogenic by reference laboratory.\n"
        "Original lab interpretation preserved for reinterpretation watch."
    )
    secondary_body = (
        "SYNTHETIC germline sequencing report — patient secondary.\n"
        "NM_000138.4:c.8051G>A (FBN1): classified as likely pathogenic by reference laboratory."
    )

    for record_id, patient_id, title, body, event in (
        (LAB_RECORD_PRIMARY, PATIENT_GENOMICS_PRIMARY, "Germline panel — primary", primary_body, now),
        (LAB_RECORD_SECONDARY, PATIENT_GENOMICS_SECONDARY, "Germline panel — secondary", secondary_body, now),
    ):
        conn.execute(
            """
            INSERT OR REPLACE INTO medx_record
            (record_id, patient_id, record_type, title, body_text, event_time, receipt_time,
             source_system, source_history_json)
            VALUES (?, ?, 'genetic_lab_report', ?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                patient_id,
                title,
                body,
                _utc_iso(event),
                _utc_iso(event),
                "synthetic-reference-lab",
                json.dumps([{"source": "synthetic-reference-lab", "received": _utc_iso(event)}]),
            ),
        )

    genomics_store.upsert_lab_finding(
        conn,
        {
            "lab_finding_id": FINDING_PAH_PRIMARY,
            "patient_id": PATIENT_GENOMICS_PRIMARY,
            "lab_report_record_id": LAB_RECORD_PRIMARY,
            "variant_key": "NM_000277.2:c.1319G>A",
            "gene_symbol": "PAH",
            "lab_classification": "likely_pathogenic",
            "lab_report_excerpt": primary_body.split("\n")[1],
            "reported_at": _utc_iso(now),
            "source_system": "synthetic-reference-lab",
        },
    )
    genomics_store.upsert_lab_finding(
        conn,
        {
            "lab_finding_id": FINDING_FBN1_SECONDARY,
            "patient_id": PATIENT_GENOMICS_SECONDARY,
            "lab_report_record_id": LAB_RECORD_SECONDARY,
            "variant_key": "NM_000138.4:c.8051G>A",
            "gene_symbol": "FBN1",
            "lab_classification": "likely_pathogenic",
            "lab_report_excerpt": secondary_body.split("\n")[1],
            "reported_at": _utc_iso(now),
            "source_system": "synthetic-reference-lab",
        },
    )

    for review_id, record_id, notes in (
        (
            PRIOR_REVIEW_PRIMARY_ID,
            LAB_RECORD_PRIMARY,
            "SYNTHETIC prior review: lab likely_pathogenic PAH accepted pending phenotype correlation.",
        ),
        (
            PRIOR_REVIEW_SECONDARY_ID,
            LAB_RECORD_SECONDARY,
            "SYNTHETIC prior review: FBN1 variant discussed; surveillance plan documented.",
        ),
    ):
        conn.execute(
            """
            INSERT OR REPLACE INTO medx_clinical_review
            (review_id, record_id, reviewer_actor_id, reviewed_at, outcome, notes)
            VALUES (?, ?, 'care-team-genetics', ?, 'reviewed', ?)
            """,
            (review_id, record_id, _utc_iso(reviewed), notes),
        )

    conn.commit()
    return {
        "patients": [PATIENT_GENOMICS_PRIMARY, PATIENT_GENOMICS_SECONDARY],
        "genetics_source": DEMO_GENETICS_SOURCE,
        "lab_findings": [FINDING_PAH_PRIMARY, FINDING_FBN1_SECONDARY],
    }