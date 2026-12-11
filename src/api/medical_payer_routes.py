"""MEDX payer prior-authorization API — Da Vinci CRD/DTR/PAS and NPHIES adapter stubs."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.payer.authz import require_payer_reader
from src.medical.payer.models import (
    CdsHooksInvokeRequest,
    DtrPopulateRequest,
    NphiesClaimRequest,
    NphiesEligibilityRequest,
    NphiesPriorAuthRequest,
    PasStubRespondRequest,
    PasSubmitRequest,
    PayerHealthResponse,
)
from src.medical.payer.service import get_payer_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

payer_router = APIRouter(prefix="/api/medical/payer", tags=["MEDX Payer"])
router = payer_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.get("/health", response_model=PayerHealthResponse)
async def payer_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> PayerHealthResponse:
    _ensure_api_enabled()
    require_payer_reader(principal)
    return get_payer_service().health(principal=principal)


@router.get("/cds-hooks")
async def payer_cds_hooks_discovery() -> Dict[str, Any]:
    """CDS Hooks discovery — proxy target for MX-23 `/cds-services` when merged."""
    _ensure_api_enabled()
    return get_payer_service().cds_hooks_discovery()


@router.post("/cds-hooks/{hook_id}")
async def payer_cds_hooks_invoke(
    hook_id: str,
    body: CdsHooksInvokeRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    if hook_id != body.hook:
        raise HTTPException(status_code=400, detail="hook_id_mismatch")
    payload = body.model_dump()
    return get_payer_service().invoke_cds_hook(payload=payload, principal=principal)


@router.post("/dtr/populate")
async def payer_dtr_populate(
    req: DtrPopulateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    return get_payer_service().populate_dtr(req, principal=principal)


@router.post("/dtr/populate-synthetic-demo")
async def payer_dtr_populate_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    return get_payer_service().populate_dtr_synthetic_demo(principal=principal)


@router.post("/pas/submit")
async def payer_pas_submit(
    req: PasSubmitRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    result = get_payer_service().submit_pas(req, principal=principal)
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/pas/stub/respond")
async def payer_pas_stub_respond(
    req: PasStubRespondRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    result = get_payer_service().pas_stub_respond(req, principal=principal)
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/nphies/eligibility")
async def payer_nphies_eligibility(
    req: NphiesEligibilityRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    result = get_payer_service().nphies_eligibility(req, principal=principal)
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/nphies/prior-authorization")
async def payer_nphies_prior_auth(
    req: NphiesPriorAuthRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    result = get_payer_service().nphies_prior_auth(req, principal=principal)
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result)
    return result


@router.post("/nphies/claim")
async def payer_nphies_claim(
    req: NphiesClaimRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_payer_reader(principal)
    result = get_payer_service().nphies_claim(req, principal=principal)
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result)
    return result
