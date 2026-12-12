"""MEDX literature intelligence API — synthetic PHS and citation-verified answers."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.literature.authz import require_literature_reader
from src.medical.literature.models import (
    LiteratureEvidenceResponse,
    LiteratureQueryRequest,
    LiteratureQueryResponse,
)
from src.medical.literature.service import get_literature_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.regulatory.boundary import regulatory_function
from src.medical.workflow.principal import MedxWorkflowPrincipal

literature_router = APIRouter(prefix="/api/medical/literature", tags=["MEDX Literature"])
router = literature_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.post("/query", response_model=LiteratureQueryResponse)
@regulatory_function(module="literature", audience="hcp")
async def literature_query(
    req: LiteratureQueryRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> LiteratureQueryResponse:
    _ensure_api_enabled()
    require_literature_reader(principal)
    return get_literature_service().run_query(
        req,
        principal=principal,
        patient_id=req.phs.patient_id,
    )


@router.get("/evidence/{evidence_id}", response_model=LiteratureEvidenceResponse)
async def literature_evidence(
    evidence_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> LiteratureEvidenceResponse:
    _ensure_api_enabled()
    require_literature_reader(principal)
    try:
        return get_literature_service().get_evidence(evidence_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="evidence_not_found") from exc
