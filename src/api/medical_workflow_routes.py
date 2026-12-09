"""MEDX workflow routes — principals, demo fixtures, and patient change brief API."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.api.medical_workflow_demo_routes import ClinicianReviewRequest, demo_router
from src.medical.workflow.models import ClinicianReviewAction
from src.medical.workflow.review_factory import get_workflow_specialist_review_service
from src.medical.workflow.specialist_review_service import refresh_proposal_comparisons
from src.medical.workflow.change_brief_service import get_medx_change_brief_service
from src.medical.workflow.comparator import SourceLifecycle
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal, get_medx_workflow_principal
from src.medical.workflow.handoff import (
    ACCEPT_SOURCE_REVISION_ROUTE,
    MARK_BRIEF_READ_ROUTE,
    PATIENT_CHANGES_ROUTE,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.service import (
    build_authorized_patient_360,
    import_gate_stub,
    review_queue_stub,
    workflow_status_payload,
)

workflow_router = APIRouter(prefix="/workflow", tags=["MEDX Workflow"])
workflow_router.include_router(demo_router)


class WorkflowPatient360Request(BaseModel):
    seed: int = Field(default=42, ge=0, le=10_000_000)
    role: Optional[str] = Field(default=None, max_length=64)
    tenant_id: Optional[str] = Field(default=None, max_length=128)
    patient_id: Optional[str] = Field(default=None, max_length=128)


class AcceptSourceRevisionBody(BaseModel):
    fields: Dict[str, str] = Field(..., description="Radiology report sections keyed by field path")
    lifecycle: SourceLifecycle = SourceLifecycle.ACTIVE
    predecessor_revision_id: Optional[str] = None
    amendment_id: Optional[str] = None
    defer_impacts: bool = False


class ReadCheckpointBody(BaseModel):
    reviewer_id: str
    event_seq: int = Field(..., ge=0)


def _require_patient(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied for workflow principal")


@workflow_router.get("/status")
async def medx_workflow_status(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return workflow_status_payload(principal=principal)


@workflow_router.post("/patient360")
async def medx_workflow_patient_360(
    req: WorkflowPatient360Request,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return build_authorized_patient_360(principal=principal, seed=req.seed)


@workflow_router.get("/demo/patient360")
async def medx_workflow_demo_patient_360(
    seed: int = 42,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return build_authorized_patient_360(principal=principal, seed=seed)


@workflow_router.get("/review/queue")
async def medx_workflow_review_queue(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return review_queue_stub(principal=principal)


@workflow_router.post("/import/gate")
async def medx_workflow_import_gate(
    source_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return import_gate_stub(principal=principal, source_id=source_id)


@workflow_router.get("/patients/{patient_id}/changes")
async def patient_change_brief(
    patient_id: str,
    reviewer_id: Optional[str] = Query(default=None),
    after_event_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    include_restricted: bool = Query(default=False),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ = PATIENT_CHANGES_ROUTE
    _require_patient(principal, patient_id)
    rid = reviewer_id or principal.actor_id
    return get_medx_change_brief_service().patient_change_brief(
        patient_id=patient_id,
        reviewer_id=rid,
        after_event_seq=after_event_seq,
        limit=limit,
        include_restricted=include_restricted,
    )


@workflow_router.post("/patients/{patient_id}/sources/{source_id}/revisions")
async def accept_source_revision(
    patient_id: str,
    source_id: str,
    body: AcceptSourceRevisionBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ = ACCEPT_SOURCE_REVISION_ROUTE
    _require_patient(principal, patient_id)
    try:
        return get_medx_change_brief_service().accept_source_revision(
            patient_id=patient_id,
            source_id=source_id,
            fields=body.fields,
            lifecycle=body.lifecycle,
            predecessor_revision_id=body.predecessor_revision_id,
            amendment_id=body.amendment_id,
            defer_impacts=body.defer_impacts,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@workflow_router.post("/patients/{patient_id}/changes/read_checkpoint")
async def mark_brief_read(
    patient_id: str,
    body: ReadCheckpointBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ = MARK_BRIEF_READ_ROUTE
    _require_patient(principal, patient_id)
    if body.reviewer_id != principal.actor_id:
        raise HTTPException(status_code=403, detail="Checkpoint reviewer must match authenticated actor")
    return get_medx_change_brief_service().mark_brief_read(
        patient_id=patient_id,
        reviewer_id=body.reviewer_id,
        event_seq=body.event_seq,
    )


@workflow_router.post("/internal/process_pending_impacts/{amendment_id}")
async def process_pending_impacts(
    amendment_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    del principal  # ops route still requires authenticated workflow principal
    try:
        return get_medx_change_brief_service().process_pending_impact_job(amendment_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@workflow_router.get("/route-decisions/{route_decision_id}")
async def workflow_route_decision(
    route_decision_id: str,
    include_restricted: bool = Query(default=False),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return get_workflow_specialist_review_service().route_decision_view(
        principal=principal,
        route_decision_id=route_decision_id,
        include_restricted=include_restricted,
    )


@workflow_router.post("/route-decisions/{route_decision_id}/refresh-comparison")
async def workflow_refresh_route_comparison(
    route_decision_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_workflow_specialist_review_service()
    return refresh_proposal_comparisons(svc, route_decision_id)


@workflow_router.post("/route-decisions/{route_decision_id}/review")
async def workflow_submit_review(
    route_decision_id: str,
    body: ClinicianReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    svc = get_workflow_specialist_review_service()
    follow_up = None
    if body.propose_follow_up:
        follow_up = {
            "propose_follow_up": True,
            "reason": body.follow_up_reason,
            "owner_actor_id": body.follow_up_owner_actor_id,
        }
    return svc.submit_review_command(
        principal=principal,
        route_decision_id=route_decision_id,
        action=body.action,
        expected_candidate_id=body.expected_candidate_id,
        expected_candidate_revision=body.expected_candidate_revision,
        expected_evidence_revision_id=body.expected_evidence_revision_id,
        corrected_summary=body.corrected_summary,
        dismiss_reason=body.dismiss_reason,
        idempotency_key=body.idempotency_key,
        follow_up=follow_up,
        include_restricted=False,
    )