"""Sync imaging report revisions when workflow report bodies change."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.medical.imaging.constants import DEMO_IMAGING_SOURCE, REPORT_REVISION_V1_ID
from src.medical.imaging.store import ensure_imaging_schema, fetch_report_revision
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.workflow.seed_demo import IMAGING_RECORD_ID


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def append_report_revision_for_record(
    conn: sqlite3.Connection,
    *,
    record_id: str,
    body_text: str,
    study_key: str,
    series_key: Optional[str] = None,
    instance_key: Optional[str] = None,
    revision_id: Optional[str] = None,
) -> Dict[str, Any]:
    ensure_imaging_schema(conn)
    rows = conn.execute(
        """
        SELECT revision_id, revision_number FROM medx_imaging_report_revision
        WHERE record_id = ? ORDER BY revision_number DESC LIMIT 1
        """,
        (record_id,),
    ).fetchone()
    prev_id = str(rows["revision_id"]) if rows else None
    prev_num = int(rows["revision_number"]) if rows else 0
    if prev_id:
        conn.execute(
            "UPDATE medx_imaging_report_revision SET superseded_by = ? WHERE revision_id = ?",
            (revision_id or f"rr-{uuid.uuid4().hex[:12]}", prev_id),
        )
    new_id = revision_id or f"rr-{uuid.uuid4().hex[:12]}"
    new_num = prev_num + 1
    conn.execute(
        """
        INSERT INTO medx_imaging_report_revision
        (revision_id, record_id, revision_number, study_key, series_key, instance_key,
         body_text, committed_at, superseded_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
        """,
        (
            new_id,
            record_id,
            new_num,
            study_key,
            series_key,
            instance_key,
            body_text,
            _utc_now(),
        ),
    )
    return {
        "revision_id": new_id,
        "revision_number": new_num,
        "superseded_revision_id": prev_id,
    }


def sync_imaging_after_amendment(
    *,
    record_id: str,
    new_body: str,
    replay: bool,
) -> Optional[Dict[str, Any]]:
    """Idempotent on replay — only append when medx_record body was updated."""
    if replay or record_id != IMAGING_RECORD_ID:
        return None
    conn = get_medx_workflow_connection()
    row = conn.execute(
        """
        SELECT study_key, series_key, instance_key FROM medx_imaging_report_revision
        WHERE record_id = ? ORDER BY revision_number DESC LIMIT 1
        """,
        (record_id,),
    ).fetchone()
    if row is None:
        return None
    study_key = str(row["study_key"])
    inst = row
    series_key = str(inst["series_key"]) if inst and inst["series_key"] else None
    instance_key = str(inst["instance_key"]) if inst and inst["instance_key"] else None
    return append_report_revision_for_record(
        conn,
        record_id=record_id,
        body_text=new_body,
        study_key=study_key,
        series_key=series_key,
        instance_key=instance_key,
    )