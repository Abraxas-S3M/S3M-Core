"""MEDX evidence grounding — clinician ask API (MX-51)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.grounding.authz import require_grounding_clinician
from src.medical.grounding.models import GroundingAskRequest, GroundingAskResponse
from src.medical.grounding.service import get_grounding_service
from src.medical.regulatory.boundary import regulatory_function
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

grounding_router = APIRouter(prefix="/api/medical/grounding", tags=["MEDX Grounding"])
router = grounding_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.post("/ask", response_model=GroundingAskResponse)
@regulatory_function(module="grounding", audience="hcp")
async def grounding_ask(
    req: GroundingAskRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> GroundingAskResponse:
    _ensure_api_enabled()
    require_grounding_clinician(principal)
    return get_grounding_service().ask(
        req,
        principal=principal,
        patient_ref=req.patient_ref,
    )
