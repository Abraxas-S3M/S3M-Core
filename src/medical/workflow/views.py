"""Read models for MEDX demo screens — timeline, change brief, follow-up inbox."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.pet.personal_baseline_service import get_personal_baseline_service
from src.medical.workflow.seed_demo import (
    CITED_TEXT,
    DEMO_SYNTHETIC_SEED,
    IMAGING_RECORD_ID,
    RECOMMENDATION_LINE,
)


def _require_patient_access(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")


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


def patient_timeline_view(*, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
    migrate_schema()
    patient_id = resolve_demo_patient_id()
    _require_patient_access(principal, patient_id)
    conn = get_medx_workflow_connection()

    patient = conn.execute(
        "SELECT display_name, synthetic_seed FROM medx_patient WHERE patient_id = ?",
        (patient_id,),
    ).fetchone()

    records: List[Dict[str, Any]] = []
    for row in conn.execute(
        """
        SELECT record_id, record_type, title, event_time, receipt_time, source_system,
               source_history_json, body_text
        FROM medx_record WHERE patient_id = ?
        ORDER BY event_time DESC
        """,
        (patient_id,),
    ):
        findings = [
            dict(f)
            for f in conn.execute(
                """
                SELECT finding_id, label, cited_text, span_start, span_end
                FROM medx_finding WHERE record_id = ?
                """,
                (row["record_id"],),
            )
        ]
        records.append(
            {
                "record_id": row["record_id"],
                "record_type": row["record_type"],
                "title": row["title"],
                "event_time": row["event_time"],
                "receipt_time": row["receipt_time"],
                "source_system": row["source_system"],
                "source_history": json.loads(row["source_history_json"] or "[]"),
                "findings": findings,
                "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
            }
        )

    baseline_timeline: List[Dict[str, Any]] = []
    try:
        baseline_timeline = get_personal_baseline_service().timeline_payload(
            principal=principal, patient_id=patient_id
        )
    except PermissionError:
        baseline_timeline = []

    return {
        "synthetic": True,
        "patient_id": patient_id,
        "display_name": patient["display_name"] if patient else patient_id,
        "records": records,
        "personal_baselines": baseline_timeline,
        "principal_actor": principal.actor_id,
    }


def change_brief_view(
    *, principal: MedxWorkflowPrincipal, impact_id: Optional[str] = None
) -> Dict[str, Any]:
    migrate_schema()
    patient_id = resolve_demo_patient_id()
    _require_patient_access(principal, patient_id)
    conn = get_medx_workflow_connection()

    if impact_id:
        impact = conn.execute(
            "SELECT * FROM medx_impact WHERE impact_id = ? AND patient_id = ?",
            (impact_id, patient_id),
        ).fetchone()
    else:
        impact = conn.execute(
            """
            SELECT * FROM medx_impact WHERE patient_id = ? AND superseded_at IS NULL
            ORDER BY effective_at DESC LIMIT 1
            """,
            (patient_id,),
        ).fetchone()

    amendment = None
    if impact is not None:
        amendment = conn.execute(
            "SELECT * FROM medx_amendment WHERE amendment_id = ?",
            (impact["amendment_id"],),
        ).fetchone()

    imaging = conn.execute(
        "SELECT body_text FROM medx_record WHERE record_id = ?",
        (IMAGING_RECORD_ID,),
    ).fetchone()
    prior_review = conn.execute(
        """
        SELECT r.* FROM medx_clinical_review r
        JOIN medx_record rec ON rec.record_id = r.record_id
        WHERE rec.patient_id = ?
        ORDER BY r.reviewed_at DESC LIMIT 1
        """,
        (patient_id,),
    ).fetchone()

    original_passage = CITED_TEXT
    amended_passage = RECOMMENDATION_LINE
    if amendment is not None:
        prior = str(amendment["prior_body"])
        new = str(amendment["new_body"])
        if RECOMMENDATION_LINE in prior:
            original_passage = RECOMMENDATION_LINE
        if "Recommend CT follow-up in 3 months" in new:
            amended_passage = "Recommend CT follow-up in 3 months for 8 mm pulmonary nodule (RUL)."
        elif RECOMMENDATION_LINE in new:
            amended_passage = RECOMMENDATION_LINE

    return {
        "synthetic": True,
        "impact_id": impact["impact_id"] if impact else None,
        "original_cited_passage": original_passage,
        "amended_passage": amended_passage if amendment else None,
        "current_report_excerpt": (imaging["body_text"] if imaging else "")[:2000],
        "prior_review": dict(prior_review) if prior_review else None,
        "reconsideration_reason": (
            "Material amendment to cited imaging recommendation requires reconsideration"
            if amendment and int(amendment["material"]) == 1
            else None
        ),
        "amendment": dict(amendment) if amendment else None,
    }


def follow_up_inbox_view(*, principal: MedxWorkflowPrincipal) -> Dict[str, Any]:
    migrate_schema()
    patient_id = resolve_demo_patient_id()
    _require_patient_access(principal, patient_id)
    conn = get_medx_workflow_connection()

    tasks: List[Dict[str, Any]] = []
    for row in conn.execute(
        """
        SELECT t.*, a.display_name AS owner_display_name
        FROM medx_follow_up_task t
        LEFT JOIN medx_actor a ON a.actor_id = t.owner_actor_id
        WHERE t.patient_id = ?
        ORDER BY t.due_at
        """,
        (patient_id,),
    ):
        events = [
            dict(e)
            for e in conn.execute(
                """
                SELECT event_type, actor_id, at_time, payload_json
                FROM medx_task_event WHERE task_id = ? ORDER BY at_time
                """,
                (row["task_id"],),
            )
        ]
        tasks.append(
            {
                "task_id": row["task_id"],
                "status": row["status"],
                "owner_actor_id": row["owner_actor_id"],
                "owner_display_name": row["owner_display_name"],
                "due_at": row["due_at"],
                "reopen_reason": row["reopen_reason"],
                "closure_requirements": json.loads(row["closure_requirements_json"] or "[]"),
                "acknowledged_at": row["acknowledged_at"],
                "acknowledged_by": row["acknowledged_by"],
                "closed_at": row["closed_at"],
                "events": events,
                "synthetic_label": "SYNTHETIC WORKFLOW TASK",
            }
        )

    return {"synthetic": True, "tasks": tasks, "principal_actor": principal.actor_id}