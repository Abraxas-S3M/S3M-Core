"""MEDX precision treatment route scoring API (MX-21)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.precision.authz import require_precision_reader
from src.medical.precision.models import (
    OutcomeUpdateRequest,
    OutcomeUpdateResponse,
    RouteExplanationResponse,
    ScoreRoutesRequest,
    ScoreRoutesResponse,
)
from src.medical.precision.treatment_route_service import get_treatment_route_score_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/precision", tags=["MEDX Precision"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.post("/{patient_id}/routes/score", response_model=ScoreRoutesResponse)
async def score_treatment_routes(
    patient_id: str,
    body: ScoreRoutesRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ScoreRoutesResponse:
    _ensure_api_enabled()
    require_precision_reader(principal)
    svc = get_treatment_route_score_service()
    return svc.score_routes(
        patient_id=patient_id,
        req=body,
        principal=principal,
        consent_tenant_id="synthetic-tenant-a",
    )


@router.get("/{patient_id}/routes/{score_id}/explanation", response_model=RouteExplanationResponse)
async def explain_treatment_route_score(
    patient_id: str,
    score_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> RouteExplanationResponse:
    _ensure_api_enabled()
    require_precision_reader(principal)
    svc = get_treatment_route_score_service()
    try:
        return svc.get_explanation(patient_id, score_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="score_not_found") from None


@router.post("/{patient_id}/routes/outcome", response_model=OutcomeUpdateResponse)
async def update_route_outcome(
    patient_id: str,
    body: OutcomeUpdateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> OutcomeUpdateResponse:
    _ensure_api_enabled()
    require_precision_reader(principal)
    svc = get_treatment_route_score_service()
    return svc.update_outcome(
        patient_id=patient_id,
        req=body,
        principal=principal,
        consent_tenant_id="synthetic-tenant-a",
    )
