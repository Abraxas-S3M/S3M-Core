"""Follow-up task actions — acknowledgment is separate from clinical review and closure."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.seed_demo import STABLE_TASK_ID


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_task(task_id: str) -> Any:
    conn = get_medx_workflow_connection()
    row = conn.execute(
        "SELECT * FROM medx_follow_up_task WHERE task_id = ?", (task_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Follow-up task not found")
    return row


def acknowledge_task(*, principal: MedxWorkflowPrincipal, task_id: str) -> Dict[str, Any]:
    migrate_schema()
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    row = _load_task(task_id)
    patient_id = str(row["patient_id"])
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")
    if str(row["status"]) != "open":
        raise HTTPException(status_code=409, detail="Only open tasks can be acknowledged")

    conn = get_medx_workflow_connection()
    now = _utc_now()
    conn.execute(
        """
        UPDATE medx_follow_up_task
        SET acknowledged_at = ?, acknowledged_by = ?
        WHERE task_id = ?
        """,
        (now, principal.actor_id, task_id),
    )
    conn.execute(
        """
        INSERT INTO medx_task_event
        (event_id, task_id, event_type, actor_id, at_time, payload_json)
        VALUES (?, ?, 'acknowledged', ?, ?, '{}')
        """,
        (f"tev-{uuid.uuid4().hex[:12]}", task_id, principal.actor_id, now),
    )
    conn.commit()
    return {"task_id": task_id, "acknowledged_at": now, "status": "open", "synthetic": True}


def transfer_task(
    *, principal: MedxWorkflowPrincipal, task_id: str, new_owner_actor_id: str
) -> Dict[str, Any]:
    migrate_schema()
    if not principal.has_capability(MedxCapability.ASSIGNMENT):
        raise HTTPException(status_code=403, detail="MEDX assignment capability required")
    row = _load_task(task_id)
    patient_id = str(row["patient_id"])
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")
    if str(row["status"]) != "open":
        raise HTTPException(status_code=409, detail="Only open tasks can be transferred")

    owner = (new_owner_actor_id or "").strip()
    if not owner:
        raise HTTPException(status_code=400, detail="new_owner_actor_id required")

    conn = get_medx_workflow_connection()
    actor_row = conn.execute(
        "SELECT actor_id FROM medx_actor WHERE actor_id = ?", (owner,)
    ).fetchone()
    if actor_row is None:
        raise HTTPException(status_code=400, detail="Unknown care-team actor")

    now = _utc_now()
    conn.execute(
        "UPDATE medx_follow_up_task SET owner_actor_id = ? WHERE task_id = ?",
        (owner, task_id),
    )
    conn.execute(
        """
        INSERT INTO medx_task_event
        (event_id, task_id, event_type, actor_id, at_time, payload_json)
        VALUES (?, ?, 'transferred', ?, ?, ?)
        """,
        (
            f"tev-{uuid.uuid4().hex[:12]}",
            task_id,
            principal.actor_id,
            now,
            json.dumps({"new_owner_actor_id": owner}, ensure_ascii=True),
        ),
    )
    conn.commit()
    return {"task_id": task_id, "owner_actor_id": owner, "synthetic": True}


def close_task_with_review(
    *,
    principal: MedxWorkflowPrincipal,
    task_id: str,
    closing_record_id: str,
    review_notes: str,
) -> Dict[str, Any]:
    migrate_schema()
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    row = _load_task(task_id)
    patient_id = str(row["patient_id"])
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")
    if str(row["status"]) != "open":
        raise HTTPException(status_code=409, detail="Task is not open")

    conn = get_medx_workflow_connection()
    record = conn.execute(
        """
        SELECT record_id, record_type FROM medx_record
        WHERE record_id = ? AND patient_id = ?
        """,
        (closing_record_id, patient_id),
    ).fetchone()
    if record is None:
        raise HTTPException(status_code=400, detail="Closing record not found for patient")
    if str(record["record_type"]) not in {"follow_up_imaging", "imaging_report"}:
        raise HTTPException(status_code=400, detail="Record type not eligible for closure")

    now = _utc_now()
    review_id = f"rev-{uuid.uuid4().hex[:12]}"
    conn.execute(
        """
        INSERT INTO medx_clinical_review
        (review_id, record_id, reviewer_actor_id, reviewed_at, outcome, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            review_id,
            closing_record_id,
            principal.actor_id,
            now,
            "reviewed_closure",
            (review_notes or "").strip() or "Synthetic closure review.",
        ),
    )
    conn.execute(
        """
        UPDATE medx_follow_up_task
        SET status = 'closed', closed_at = ?, closing_record_id = ?, closing_review_id = ?
        WHERE task_id = ?
        """,
        (now, closing_record_id, review_id, task_id),
    )
    conn.execute(
        """
        INSERT INTO medx_task_event
        (event_id, task_id, event_type, actor_id, at_time, payload_json)
        VALUES (?, ?, 'closed', ?, ?, ?)
        """,
        (
            f"tev-{uuid.uuid4().hex[:12]}",
            task_id,
            principal.actor_id,
            now,
            json.dumps({"review_id": review_id, "closing_record_id": closing_record_id}, ensure_ascii=True),
        ),
    )
    conn.commit()
    return {
        "task_id": task_id,
        "status": "closed",
        "closing_review_id": review_id,
        "synthetic": True,
    }


def default_demo_task_id() -> str:
    return STABLE_TASK_ID