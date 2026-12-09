"""MEDX workflow demo routes — fixture auth, persisted SQLite, synthetic only."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.intake import submit_report_amendment
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.seed_demo import (
    FOLLOWUP_RECORD_ID,
    IMAGING_RECORD_ID,
    body_after_material_amendment,
    body_after_unrelated_edit,
    reset_demo_database,
    seed_demo_workflow,
)
from src.medical.workflow.tasks_service import (
    acknowledge_task,
    close_task_with_review,
    default_demo_task_id,
    transfer_task,
)
from src.medical.imaging.connector import connector_snapshot
from src.medical.imaging.media import load_media_bytes
from src.medical.imaging.review_service import access_probe_study, multimodal_review_panel
from src.medical.imaging.store import ensure_imaging_schema, fetch_instance, fetch_study
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.workflow.views import change_brief_view, follow_up_inbox_view, patient_timeline_view

demo_router = APIRouter(prefix="/demo", tags=["MEDX Workflow Demo"])


class AmendmentRequest(BaseModel):
    record_id: str = Field(default=IMAGING_RECORD_ID, max_length=128)


class TransferRequest(BaseModel):
    new_owner_actor_id: str = Field(..., min_length=1, max_length=128)


class CloseTaskRequest(BaseModel):
    closing_record_id: str = Field(..., min_length=1, max_length=128)
    review_notes: str = Field(default="", max_length=4096)


@demo_router.post("/seed")
async def medx_demo_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    summary = seed_demo_workflow()
    summary["seeded_by"] = principal.actor_id
    return summary


@demo_router.post("/reset")
async def medx_demo_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    reset_demo_database()
    summary = seed_demo_workflow()
    summary["reset_by"] = principal.actor_id
    return summary


@demo_router.get("/timeline")
async def medx_demo_timeline(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return patient_timeline_view(principal=principal)


@demo_router.get("/change-brief")
async def medx_demo_change_brief(
    impact_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return change_brief_view(principal=principal, impact_id=impact_id)


@demo_router.get("/follow-up-inbox")
async def medx_demo_follow_up_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return follow_up_inbox_view(principal=principal)


@demo_router.post("/controls/unrelated-edit")
async def medx_demo_unrelated_edit(
    req: AmendmentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return submit_report_amendment(
        principal=principal,
        record_id=req.record_id,
        new_body=body_after_unrelated_edit(),
        intake_kind="unrelated_edit",
    )


def _current_record_body(record_id: str) -> str:
    migrate_schema()
    row = get_medx_workflow_connection().execute(
        "SELECT body_text FROM medx_record WHERE record_id = ?", (record_id,)
    ).fetchone()
    if row is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Record not found")
    return str(row["body_text"])


@demo_router.post("/controls/material-amendment")
async def medx_demo_material_amendment(
    req: AmendmentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    current = _current_record_body(req.record_id)
    return submit_report_amendment(
        principal=principal,
        record_id=req.record_id,
        new_body=body_after_material_amendment(current),
        intake_kind="material_amendment",
    )


@demo_router.post("/controls/replay-amendment")
async def medx_demo_replay_amendment(
    req: AmendmentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    current = _current_record_body(req.record_id)
    return submit_report_amendment(
        principal=principal,
        record_id=req.record_id,
        new_body=body_after_material_amendment(current),
        intake_kind="replay_amendment",
    )


@demo_router.post("/tasks/{task_id}/acknowledge")
async def medx_demo_acknowledge_task(
    task_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return acknowledge_task(principal=principal, task_id=task_id)


@demo_router.post("/tasks/{task_id}/transfer")
async def medx_demo_transfer_task(
    task_id: str,
    req: TransferRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return transfer_task(
        principal=principal, task_id=task_id, new_owner_actor_id=req.new_owner_actor_id
    )


@demo_router.post("/tasks/{task_id}/close")
async def medx_demo_close_task(
    task_id: str,
    req: CloseTaskRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return close_task_with_review(
        principal=principal,
        task_id=task_id,
        closing_record_id=req.closing_record_id,
        review_notes=req.review_notes,
    )


@demo_router.get("/meta")
async def medx_demo_meta(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return {
        "synthetic": True,
        "default_task_id": default_demo_task_id(),
        "default_record_id": IMAGING_RECORD_ID,
        "followup_record_id": FOLLOWUP_RECORD_ID,
        "fixture_actor": principal.actor_id,
        "multimodal_review_path": "/api/medx/workflow/demo/multimodal-review",
        "imaging_connectors": connector_snapshot(),
    }


@demo_router.get("/multimodal-review")
async def medx_demo_multimodal_review(
    selected_study_key: Optional[str] = None,
    report_revision_id: Optional[str] = None,
    checkpoint_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return multimodal_review_panel(
        principal=principal,
        selected_study_key=selected_study_key,
        report_revision_id=report_revision_id,
        checkpoint_id=checkpoint_id,
    )


@demo_router.get("/imaging/access/{study_key:path}")
async def medx_demo_imaging_access_probe(
    study_key: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return access_probe_study(principal=principal, study_key=study_key)


def _serve_instance_media(
    *,
    principal: MedxWorkflowPrincipal,
    instance_key: str,
    thumbnail: bool,
) -> Response:
    ensure_imaging_schema()
    conn = get_medx_workflow_connection()
    inst = fetch_instance(conn, instance_key)
    if inst is None:
        raise HTTPException(status_code=404, detail="Instance not found")
    study = fetch_study(conn, str(inst["study_key"]))
    if study is None:
        raise HTTPException(status_code=404, detail="Study not found")
    rel = inst["thumbnail_relative_path"] if thumbnail else inst["media_relative_path"]
    data, content_type, meta = load_media_bytes(
        principal=principal,
        bound_patient_id=str(study["patient_id"]),
        patient_binding_verified=bool(study["patient_binding_verified"]),
        source_system=str(inst["source_system"]),
        relative_path=str(rel) if rel else None,
        entity_kind="instance",
        entity_key=instance_key,
    )
    if data is None:
        import json

        reasons = meta.get("reasons") or []
        missing = any(r.get("reason_code") == "media_missing" for r in reasons)
        status_code = 404 if missing else 403
        return Response(
            content=json.dumps(meta),
            media_type="application/json",
            status_code=status_code,
        )
    return Response(content=data, media_type=content_type)


@demo_router.get("/imaging/media/{instance_key:path}")
async def medx_demo_imaging_media(
    instance_key: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Response:
    return _serve_instance_media(principal=principal, instance_key=instance_key, thumbnail=False)


@demo_router.get("/imaging/thumbnail/{instance_key:path}")
async def medx_demo_imaging_thumbnail(
    instance_key: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Response:
    return _serve_instance_media(principal=principal, instance_key=instance_key, thumbnail=True)