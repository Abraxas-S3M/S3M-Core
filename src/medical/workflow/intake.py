"""Report intake and amendment classification — drives follow-up task reopen rules."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.demo_change_brief_bridge import (
    demo_finding_constants,
    record_demo_report_amendment_in_change_brief,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.review_factory import get_demo_specialist_review_service
from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID

_OBLIGATION_IMAGING_NODULE = "imaging-nodule-followup"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fingerprint(*, record_id: str, new_body: str, intake_kind: str) -> str:
    # Replay dedupes on canonical amended body, not intake channel label.
    del intake_kind
    digest = hashlib.sha256(f"{record_id}|{new_body}".encode("utf-8")).hexdigest()
    return digest[:32]


def _load_finding_for_record(record_id: str) -> Tuple[str, str, int, int]:
    conn = get_medx_workflow_connection()
    row = conn.execute(
        """
        SELECT finding_id, cited_text, span_start, span_end
        FROM medx_finding WHERE record_id = ? LIMIT 1
        """,
        (record_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Cited finding not found for record")
    return (
        str(row["finding_id"]),
        str(row["cited_text"]),
        int(row["span_start"]),
        int(row["span_end"]),
    )


def _cited_passage_changed(prior_body: str, new_body: str, span_start: int, span_end: int, cited_text: str) -> bool:
    prior_slice = prior_body[span_start:span_end]
    new_slice = new_body[span_start:span_end] if span_end <= len(new_body) else ""
    if prior_slice != cited_text and cited_text in prior_body:
        # tolerate seed drift: compare canonical cited substring presence
        prior_hit = cited_text in prior_body
        new_hit = cited_text in new_body
        if prior_hit and not new_hit:
            return True
    if prior_slice != new_slice:
        return True
    if cited_text in prior_body and cited_text not in new_body:
        return True
    # Material when recommendation sentence changes even if span bounds drift slightly.
    marker = "Recommend CT follow-up"
    prior_rec = _extract_recommendation_line(prior_body)
    new_rec = _extract_recommendation_line(new_body)
    if prior_rec and new_rec and prior_rec != new_rec:
        return True
    return False


def _extract_recommendation_line(body: str) -> Optional[str]:
    for line in body.splitlines():
        stripped = line.strip().lstrip("-").strip()
        if stripped.startswith("Recommend "):
            return stripped
    return None


def _append_source_history(conn, record_id: str, *, source: str, receipt_time: str, note: str) -> None:
    row = conn.execute(
        "SELECT source_history_json FROM medx_record WHERE record_id = ?", (record_id,)
    ).fetchone()
    if row is None:
        return
    import json

    history: List[Dict[str, Any]] = json.loads(row["source_history_json"] or "[]")
    history.append({"source": source, "receipt_time": receipt_time, "note": note})
    conn.execute(
        "UPDATE medx_record SET source_history_json = ?, receipt_time = ? WHERE record_id = ?",
        (json.dumps(history, ensure_ascii=True), receipt_time, record_id),
    )


def submit_report_amendment(
    *,
    principal: MedxWorkflowPrincipal,
    record_id: str,
    new_body: str,
    intake_kind: str,
    source_system: str = "synthetic-radiology-pacs",
) -> Dict[str, Any]:
    """Apply intake logic; unrelated edits never reopen closed tasks."""
    migrate_schema()
    conn = get_medx_workflow_connection()
    row = conn.execute(
        "SELECT record_id, patient_id, body_text FROM medx_record WHERE record_id = ?",
        (record_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Imaging record not found")
    patient_id = str(row["patient_id"])
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")

    imaging_revision = None
    prior_body = str(row["body_text"])
    if not isinstance(new_body, str) or not new_body.strip():
        raise HTTPException(status_code=400, detail="new_body required")

    _, cited_text, span_start, span_end = _load_finding_for_record(record_id)
    material = False
    if intake_kind == "material_amendment":
        material = _cited_passage_changed(prior_body, new_body, span_start, span_end, cited_text)
    elif intake_kind == "unrelated_edit":
        material = False
    elif intake_kind == "replay_amendment":
        material = _cited_passage_changed(prior_body, new_body, span_start, span_end, cited_text)
    else:
        raise HTTPException(status_code=400, detail="Unknown intake_kind")

    fingerprint = _fingerprint(record_id=record_id, new_body=new_body, intake_kind=intake_kind)
    existing = conn.execute(
        "SELECT amendment_id FROM medx_amendment WHERE record_id = ? AND fingerprint = ?",
        (record_id, fingerprint),
    ).fetchone()
    received_at = _utc_now()
    if existing is not None:
        amendment_id = str(existing["amendment_id"])
        replay = True
        stored = conn.execute(
            "SELECT material FROM medx_amendment WHERE amendment_id = ?",
            (amendment_id,),
        ).fetchone()
        material = bool(int(stored["material"])) if stored is not None else material
    else:
        amendment_id = f"amd-{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO medx_amendment
            (amendment_id, record_id, actor_id, received_at, prior_body, new_body, material, fingerprint, intake_kind)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                amendment_id,
                record_id,
                principal.actor_id,
                received_at,
                prior_body,
                new_body,
                1 if material else 0,
                fingerprint,
                intake_kind,
            ),
        )
        _append_source_history(
            conn,
            record_id,
            source=source_system,
            receipt_time=received_at,
            note=f"intake:{intake_kind}",
        )
        conn.execute(
            "UPDATE medx_record SET body_text = ? WHERE record_id = ?",
            (new_body, record_id),
        )
        replay = False

    impact_id: Optional[str] = None
    task_id: Optional[str] = None
    task_reopened = False
    task_stayed_closed = False

    if material:
        impact_row = conn.execute(
            "SELECT impact_id, amendment_id FROM medx_impact WHERE amendment_id = ?",
            (amendment_id,),
        ).fetchone()
        if impact_row is None:
            impact_id = f"imp-{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO medx_impact
                (impact_id, amendment_id, obligation_key, patient_id, effective_at, superseded_at)
                VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (impact_id, amendment_id, _OBLIGATION_IMAGING_NODULE, patient_id, received_at),
            )
        elif impact_row is not None:
            impact_id = str(impact_row["impact_id"])

        task_row = conn.execute(
            """
            SELECT task_id, status FROM medx_follow_up_task
            WHERE patient_id = ? AND obligation_key = ?
            """,
            (patient_id, _OBLIGATION_IMAGING_NODULE),
        ).fetchone()
        if task_row is not None:
            task_id = str(task_row["task_id"])
            status = str(task_row["status"])
            if status == "closed":
                conn.execute(
                    """
                    UPDATE medx_follow_up_task
                    SET status = 'open', reopen_reason = ?, acknowledged_at = NULL, acknowledged_by = NULL,
                        closed_at = NULL, closing_record_id = NULL, closing_review_id = NULL
                    WHERE task_id = ?
                    """,
                    (
                        "Material amendment to cited imaging recommendation requires reconsideration",
                        task_id,
                    ),
                )
                _log_task_event(
                    conn,
                    task_id=task_id,
                    event_type="reopened",
                    actor_id=principal.actor_id,
                    payload={"amendment_id": amendment_id, "impact_id": impact_id},
                )
                task_reopened = True
            else:
                task_stayed_closed = False
        else:
            task_id = f"fu-imaging-nodule-demo"
            conn.execute(
                """
                INSERT INTO medx_follow_up_task
                (task_id, patient_id, obligation_key, status, owner_actor_id, due_at, reopen_reason,
                 closure_requirements_json, prior_review_id)
                VALUES (?, ?, ?, 'open', ?, ?, ?, ?, NULL)
                """,
                (
                    task_id,
                    patient_id,
                    _OBLIGATION_IMAGING_NODULE,
                    principal.actor_id,
                    received_at,
                    "New material imaging amendment",
                    '["eligible_follow_up_result","documented_clinical_review"]',
                ),
            )
            task_reopened = True
    else:
        task_row = conn.execute(
            """
            SELECT task_id, status FROM medx_follow_up_task
            WHERE patient_id = ? AND obligation_key = ?
            """,
            (patient_id, _OBLIGATION_IMAGING_NODULE),
        ).fetchone()
        if task_row is not None:
            task_id = str(task_row["task_id"])
            if str(task_row["status"]) == "closed":
                task_stayed_closed = True

    if not replay:
        from src.medical.imaging.revisions import sync_imaging_after_amendment

        imaging_revision = sync_imaging_after_amendment(
            record_id=record_id,
            new_body=new_body,
            replay=replay,
        )

    # Sync Prompt 12–15 change-brief persistence and specialist route decisions for demo patients.
    if material:
        from src.medical.workflow.demo_change_brief_bridge import _fields_from_report_body
        from src.medical.workflow.models import RouteDecisionStatus

        review_svc = get_demo_specialist_review_service()
        existing_route = review_svc.store.get_route_decision(STABLE_ROUTE_DECISION_ID)
        prior_completed = (
            existing_route is not None
            and str(existing_route.get("status")) == RouteDecisionStatus.COMPLETED.value
        )
        cb_result = record_demo_report_amendment_in_change_brief(
            prior_body=prior_body,
            new_body=new_body,
            amendment_id=amendment_id,
        )
        review_svc.ensure_disagreement_for_material_amendment(
            change_amendment_id=str(cb_result["amendment_id"]),
            demo_amendment_id=amendment_id,
            demo_impact_id=impact_id,
            evidence_revision_id=str(cb_result["revision_id"]),
            source_fields=_fields_from_report_body(new_body),
        )
        if prior_completed:
            review_svc.mark_route_for_reconsideration(str(cb_result["amendment_id"]))
            meta = demo_finding_constants()
            revisions = review_svc.store.list_finding_revisions(meta["finding_id"])
            if revisions and revisions[-1]["review_state"] == "approved":
                review_svc.store._conn.execute(
                    "UPDATE finding_revisions SET review_state = ? WHERE finding_revision_id = ?",
                    ("pending_review", revisions[-1]["finding_revision_id"]),
                )
                review_svc.store._conn.commit()

    conn.commit()

    effective_impacts = conn.execute(
        """
        SELECT COUNT(*) AS c FROM medx_impact
        WHERE patient_id = ? AND obligation_key = ? AND superseded_at IS NULL
        """,
        (patient_id, _OBLIGATION_IMAGING_NODULE),
    ).fetchone()
    open_tasks = conn.execute(
        """
        SELECT COUNT(*) AS c FROM medx_follow_up_task
        WHERE patient_id = ? AND obligation_key = ? AND status = 'open'
        """,
        (patient_id, _OBLIGATION_IMAGING_NODULE),
    ).fetchone()

    return {
        "synthetic": True,
        "amendment_id": amendment_id,
        "replay": replay,
        "material": material,
        "impact_id": impact_id,
        "task_id": task_id,
        "task_reopened": task_reopened,
        "task_stayed_closed": task_stayed_closed,
        "effective_impact_count": int(effective_impacts["c"] if effective_impacts else 0),
        "open_task_count": int(open_tasks["c"] if open_tasks else 0),
        "imaging_report_revision": imaging_revision,
    }


def _log_task_event(conn, *, task_id: str, event_type: str, actor_id: str, payload: Dict[str, Any]) -> None:
    import json

    conn.execute(
        """
        INSERT INTO medx_task_event (event_id, task_id, event_type, actor_id, at_time, payload_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            f"tev-{uuid.uuid4().hex[:12]}",
            task_id,
            event_type,
            actor_id,
            _utc_now(),
            json.dumps(payload, ensure_ascii=True),
        ),
    )