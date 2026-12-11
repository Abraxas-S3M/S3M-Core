"""SMART on FHIR launch API (MX-23) — PKCE, server-side tokens only."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query

from src.medical.flags import medx_api_enabled
from src.medical.smart_interop.models import (
    SmartInteropHealthResponse,
    SmartLaunchBeginRequest,
    SmartSandboxAuthorizeRequest,
    SmartTokenExchangeRequest,
)
from src.medical.smart_interop.service import SmartInteropService, get_smart_interop_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/smart", tags=["MEDX SMART Interop"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.get("/health", response_model=SmartInteropHealthResponse)
async def smart_interop_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: SmartInteropService = Depends(lambda: get_smart_interop_service()),
) -> SmartInteropHealthResponse:
    _ensure_api_enabled()
    return svc.health(principal=principal)


@router.post("/launch/begin")
async def smart_launch_begin(
    body: SmartLaunchBeginRequest,
    _: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: SmartInteropService = Depends(lambda: get_smart_interop_service()),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.launch.begin_launch(
        redirect_uri=body.redirect_uri,
        launch_mode=body.launch_mode,
        code_verifier=body.code_verifier,
        iss=body.iss,
        smart_launch=body.launch,
    )


@router.get("/authorize")
async def smart_authorize_redirect(
    state: str = Query(min_length=8),
    svc: SmartInteropService = Depends(lambda: get_smart_interop_service()),
) -> Dict[str, str]:
    """Synthetic SMART authorization server step — issues code for recorded sandbox flow."""
    _ensure_api_enabled()
    result = svc.launch.complete_sandbox_authorize(state=state)
    return {"authorization_code": result["code"], "state": result["state"]}


@router.post("/authorize")
async def smart_authorize_post(
    body: SmartSandboxAuthorizeRequest,
    svc: SmartInteropService = Depends(lambda: get_smart_interop_service()),
) -> Dict[str, str]:
    _ensure_api_enabled()
    return svc.launch.complete_sandbox_authorize(
        state=body.state,
        patient_fhir_id=body.patient_fhir_id,
        fhir_user=body.fhir_user,
    )


@router.post("/token")
async def smart_token_exchange(
    body: SmartTokenExchangeRequest,
    _: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: SmartInteropService = Depends(lambda: get_smart_interop_service()),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.launch.exchange_code(code=body.code, code_verifier=body.code_verifier)


@router.get("/session/{state}")
async def smart_session_summary(
    state: str,
    _: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: SmartInteropService = Depends(lambda: get_smart_interop_service()),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.launch.session_summary(state=state)
