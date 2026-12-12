"""MEDX integrative evidence API — unified scale across modalities."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.integrative.authz import require_integrative_reader
from src.medical.integrative.models import (
    EvaluateInterventionRequest,
    EvaluateInterventionResponse,
    IntegrativeAssessmentsResponse,
    IntegrativeHealthResponse,
    InterventionListResponse,
)
from src.medical.integrative.service import get_integrative_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.regulatory.boundary import regulatory_function
from src.medical.workflow.principal import MedxWorkflowPrincipal

integrative_router = APIRouter(prefix="/api/medical/integrative", tags=["MEDX Integrative"])
router = integrative_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.get("/health", response_model=IntegrativeHealthResponse)
async def integrative_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> IntegrativeHealthResponse:
    _ensure_api_enabled()
    require_integrative_reader(principal)
    return get_integrative_service().health(principal=principal, patient_ref="synthetic-demo")


@router.get("/interventions", response_model=InterventionListResponse)
async def list_interventions(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> InterventionListResponse:
    _ensure_api_enabled()
    require_integrative_reader(principal)
    return get_integrative_service().list_interventions()


@router.post("/evaluate", response_model=EvaluateInterventionResponse)
@regulatory_function(module="integrative", audience="hcp")
async def evaluate_intervention(
    req: EvaluateInterventionRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> EvaluateInterventionResponse:
    _ensure_api_enabled()
    require_integrative_reader(principal)
    try:
        return get_integrative_service().evaluate(
            req,
            principal=principal,
            patient_ref=req.patient_ref,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="intervention_not_found") from exc


@router.get("/assessments/{patient_ref}", response_model=IntegrativeAssessmentsResponse)
async def patient_assessments(
    patient_ref: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> IntegrativeAssessmentsResponse:
    _ensure_api_enabled()
    require_integrative_reader(principal)
    return get_integrative_service().assessments_for_patient(patient_ref)
