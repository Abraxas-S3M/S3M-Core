"""MEDX public biomedical knowledge API — governed egress and caching."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query

from src.medical.flags import medx_api_enabled
from src.medical.knowledge.authz import require_knowledge_reader
from src.medical.knowledge.service import get_knowledge_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

knowledge_router = APIRouter(prefix="/api/medical/knowledge", tags=["MEDX Knowledge"])
router = knowledge_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


@knowledge_router.get("/sources")
async def knowledge_list_sources(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_knowledge_reader(principal)
    return {"sources": get_knowledge_service().list_sources(), "draft_notice": "DRAFT — clinician review required"}


@knowledge_router.get("/search")
async def knowledge_search(
    source: str = Query(..., min_length=1),
    q: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_knowledge_reader(principal)
    svc = get_knowledge_service()
    try:
        return svc.search(source, q)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@knowledge_router.get("/{source}/{record_id}")
async def knowledge_get_record(
    source: str,
    record_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_knowledge_reader(principal)
    svc = get_knowledge_service()
    try:
        return svc.get_record(source, record_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
