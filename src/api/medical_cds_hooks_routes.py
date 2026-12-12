"""CDS Hooks discovery and hook endpoints (MX-23) — mounted at /cds-services."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from fastapi import APIRouter, Depends, Header, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.smart_interop.cds_jwt import validate_cds_jwt
from src.medical.regulatory.boundary import regulatory_function
from src.medical.smart_interop.cds_models import CdsHookCardsResponse
from src.medical.smart_interop.cds_service import CdsHooksService, get_cds_hooks_service

router = APIRouter(prefix="/cds-services", tags=["MEDX CDS Hooks"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


async def require_cds_jwt(authorization: str | None = Header(default=None)) -> Mapping[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="cds_jwt_required")
    token = authorization.split(" ", 1)[1].strip()
    return validate_cds_jwt(token)


@router.get("/")
async def cds_discovery(svc: CdsHooksService = Depends(get_cds_hooks_service)) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.discovery_document()


@router.post("/patient-view", response_model=CdsHookCardsResponse)
@regulatory_function(module="smart_interop", audience="hcp")
async def cds_patient_view(
    body: Dict[str, Any],
    _: Mapping[str, Any] = Depends(require_cds_jwt),
    svc: CdsHooksService = Depends(get_cds_hooks_service),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.patient_view(body)


@router.post("/order-select", response_model=CdsHookCardsResponse)
@regulatory_function(module="smart_interop", audience="hcp")
async def cds_order_select(
    body: Dict[str, Any],
    _: Mapping[str, Any] = Depends(require_cds_jwt),
    svc: CdsHooksService = Depends(get_cds_hooks_service),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.medication_hook(body, hook="order-select")


@router.post("/order-sign", response_model=CdsHookCardsResponse)
@regulatory_function(module="smart_interop", audience="hcp")
async def cds_order_sign(
    body: Dict[str, Any],
    _: Mapping[str, Any] = Depends(require_cds_jwt),
    svc: CdsHooksService = Depends(get_cds_hooks_service),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.medication_hook(body, hook="order-sign")


@router.post("/feedback")
async def cds_feedback(
    body: Dict[str, Any],
    _: Mapping[str, Any] = Depends(require_cds_jwt),
    svc: CdsHooksService = Depends(get_cds_hooks_service),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return svc.record_feedback(body)
