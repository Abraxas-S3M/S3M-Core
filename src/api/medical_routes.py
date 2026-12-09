"""MEDX healthcare routes — synthetic FHIR only; isolated from military inference paths."""

from __future__ import annotations

import logging
from typing import Any, Dict, Union

from fastapi import APIRouter, HTTPException

from src.api.medical_models import (
    FollowUpInboxResponse,
    FollowUpWorkflowActionRequest,
    MedxStatusResponse,
    Patient360Request,
    Patient360Response,
    PreflightResponse,
    RegistryResponse,
    RoleDeniedResponse,
)
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.follow_up.service import get_follow_up_inbox_service
from src.medical.flags import medx_api_enabled
from src.medical.orchestrator import get_medx_orchestrator
from src.medical.registry import MedxModelRegistry

LOGGER = logging.getLogger(__name__)

medical_router = APIRouter(prefix="/api/medx", tags=["MEDX Healthcare"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


@medical_router.get("/status", response_model=MedxStatusResponse)
async def medx_status() -> MedxStatusResponse:
    _ensure_api_enabled()
    return MedxStatusResponse(**get_medx_orchestrator().status())


@medical_router.get("/registry", response_model=RegistryResponse)
async def medx_registry() -> RegistryResponse:
    _ensure_api_enabled()
    summary = MedxModelRegistry.from_config().summary()
    return RegistryResponse(**summary)


@medical_router.get("/preflight", response_model=PreflightResponse)
async def medx_preflight(skip_r2: bool = True) -> PreflightResponse:
    _ensure_api_enabled()
    report = get_medx_orchestrator().preflight(skip_r2=skip_r2)
    return PreflightResponse(**report)


@medical_router.post(
    "/patient360",
    response_model=Union[Patient360Response, RoleDeniedResponse],
)
async def medx_patient_360(req: Patient360Request) -> Dict[str, Any]:
    _ensure_api_enabled()
    payload = get_medx_orchestrator().patient_360(seed=req.seed, role=req.role)
    if payload.get("error") == "role_denied":
        return payload
    return payload


@medical_router.get("/patient360/demo", response_model=Union[Patient360Response, RoleDeniedResponse])
async def medx_patient_360_demo(seed: int = 42) -> Dict[str, Any]:
    _ensure_api_enabled()
    return await medx_patient_360(Patient360Request(seed=seed, role="medx_demo"))


@medical_router.get("/audits")
async def medx_upstream_audits() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().upstream_audits()


@medical_router.get("/integrations")
async def medx_integrations(patient_id: str = "synthetic-demo") -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().integrations(patient_id=patient_id)


@medical_router.get("/admission")
async def medx_model_admission() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().model_admission()


@medical_router.get("/fhir/backend")
async def medx_fhir_backend() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_orchestrator().status()["fhir_backend"]


def _follow_up_router() -> FollowUpWorkflowRouter:
    return FollowUpWorkflowRouter(get_follow_up_inbox_service())


@medical_router.get("/workflow/follow-up/inbox", response_model=FollowUpInboxResponse)
async def medx_follow_up_inbox(
    viewer_id: str,
    role: str = "clinician",
    status: str | None = None,
    patient_id: str | None = None,
    overdue_only: bool = False,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    return _follow_up_router().query_inbox(
        {
            "viewer_id": viewer_id,
            "role": role,
            "status": status,
            "patient_id": patient_id,
            "overdue_only": overdue_only,
        }
    )


@medical_router.get("/workflow/follow-up/obligations/{obligation_id}")
async def medx_follow_up_obligation(obligation_id: str) -> Dict[str, Any]:
    _ensure_api_enabled()
    return _follow_up_router().get_obligation(obligation_id)


@medical_router.post("/workflow/follow-up/actions")
async def medx_follow_up_action(req: FollowUpWorkflowActionRequest) -> Dict[str, Any]:
    _ensure_api_enabled()
    payload = req.model_dump(exclude_none=True)
    return _follow_up_router().dispatch(payload)


@medical_router.get("/workflow/follow-up/notifications/{recipient_id}")
async def medx_follow_up_notifications(recipient_id: str) -> Dict[str, Any]:
    _ensure_api_enabled()
    return {
        "recipient_id": recipient_id,
        "notifications": get_follow_up_inbox_service().list_notifications(recipient_id),
    }