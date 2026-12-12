"""MEDX terminology API — FHIR-style CodeSystem operations (MX-48)."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.terminology.authz import require_terminology_principal
from src.medical.terminology.fhir_params import (
    lookup_response,
    parse_lookup_request,
    parse_translate_request,
    search_response,
    translate_response,
)
from src.medical.terminology.service import get_terminology_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

terminology_router = APIRouter(prefix="/api/medical/terminology", tags=["MEDX Terminology"])
router = terminology_router

_DRAFT = "DRAFT — clinician review required"


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


class FhirParametersBody(BaseModel):
    resourceType: str = Field(default="Parameters")
    parameter: list[Dict[str, Any]] = Field(default_factory=list)


@terminology_router.post("/$lookup")
async def terminology_lookup(
    body: FhirParametersBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_terminology_principal(principal)
    try:
        system, code = parse_lookup_request(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    concept = get_terminology_service().lookup(system, code)
    return lookup_response(concept, found=concept is not None)


@terminology_router.post("/$translate")
async def terminology_translate(
    body: FhirParametersBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_terminology_principal(principal)
    try:
        code, from_system, to_system = parse_translate_request(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    result = get_terminology_service().translate(code, from_system, to_system)
    return translate_response(result)


@terminology_router.get("/search")
async def terminology_search(
    system: str = Query(..., min_length=1),
    filter: str = Query(..., min_length=1, alias="filter"),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_terminology_principal(principal)
    concepts = get_terminology_service().search(system, filter)
    return search_response(concepts)


@terminology_router.get("/status")
async def terminology_status(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_terminology_principal(principal)
    status = get_terminology_service().status()
    return status.model_dump()
