"""Demo patient row resolution — shared by workflow views and patient companion binding."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.demo_constants import DEMO_SYNTHETIC_SEED


def resolve_demo_patient_id() -> str:
    migrate_schema()
    conn = get_medx_workflow_connection()
    row = conn.execute(
        "SELECT patient_id FROM medx_patient WHERE synthetic_seed = ? LIMIT 1",
        (DEMO_SYNTHETIC_SEED,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Demo patient not seeded")
    return str(row["patient_id"])