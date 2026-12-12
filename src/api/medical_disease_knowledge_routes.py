"""MEDX disease knowledge API — rare-disease phenotype ranking (MX-52)."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException

from src.medical.disease_knowledge.authz import require_disease_knowledge_reader
from src.medical.disease_knowledge.models import (
    DiseaseKnowledgeHealthResponse,
    PhenotypeRankRequest,
    RareDiseaseConsideration,
)
from src.medical.disease_knowledge.service import get_disease_knowledge_service
from src.medical.flags import medx_api_enabled
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/disease_knowledge", tags=["MEDX Disease Knowledge"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.get("/health", response_model=DiseaseKnowledgeHealthResponse)
async def disease_knowledge_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> DiseaseKnowledgeHealthResponse:
    _ensure_api_enabled()
    require_disease_knowledge_reader(principal)
    return get_disease_knowledge_service().health()


@router.post("/rank", response_model=List[RareDiseaseConsideration])
async def rank_rare_diseases(
    body: PhenotypeRankRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> List[RareDiseaseConsideration]:
    _ensure_api_enabled()
    require_disease_knowledge_reader(principal)
    try:
        return get_disease_knowledge_service().rank_rare_diseases(body)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
