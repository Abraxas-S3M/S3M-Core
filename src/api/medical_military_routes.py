"""MEDX military health API — exposure, readiness aggregates, medical board packets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.military.authz import (
    deny_commander_diagnosis_detail,
    require_clinician_board_access,
    require_commander_readiness,
    require_military_reader,
)
from src.medical.military.models import ExposureEvent
from src.medical.military.service import get_military_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

military_router = APIRouter(prefix="/api/medical/military", tags=["MEDX Military"])
router = military_router

_I18N_ROOT = Path(__file__).resolve().parents[2] / "configs" / "medical" / "i18n"


def _load_i18n(locale: str) -> Dict[str, str]:
    path = _I18N_ROOT / f"military.{locale}.json"
    if not path.is_file():
        path = _I18N_ROOT / "military.en.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in (data or {}).items()}


class RecordExposureRequest(BaseModel):
    patient_ref: str = Field(..., min_length=1, max_length=128)
    event: ExposureEvent


@military_router.get("/i18n")
async def military_i18n(locale: str = "en") -> Dict[str, str]:
    loc = "ar" if locale.lower().startswith("ar") else "en"
    return _load_i18n(loc)


@military_router.get("/health")
async def military_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_military_reader(principal)
    resp = get_military_service().health(
        principal=principal,
        tenant_id=principal.tenant_id,
        consent_subject_id="synthetic",
    )
    return resp.model_dump()


@military_router.get("/readiness/unit/{unit_id}")
async def military_unit_readiness(
    unit_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_commander_readiness(principal)
    agg = get_military_service().unit_readiness(principal=principal, unit_id=unit_id)
    return agg.model_dump()


@military_router.get("/exposure/signature/{patient_ref}")
async def military_exposure_signature(
    patient_ref: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_military_reader(principal)
    deny_commander_diagnosis_detail(principal)
    try:
        sig = get_military_service().exposure_signature(principal=principal, patient_ref=patient_ref)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return sig.model_dump()


@military_router.get("/medical-board/{packet_id}")
async def military_medical_board_clinician(
    packet_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_clinician_board_access(principal)
    deny_commander_diagnosis_detail(principal)
    try:
        packet = get_military_service().clinician_board_packet(principal=principal, packet_id=packet_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if packet is None:
        raise HTTPException(status_code=404, detail="packet_not_found")
    return packet.model_dump()


@military_router.get("/medical-board/{packet_id}/commander-summary")
async def military_medical_board_commander(
    packet_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_commander_readiness(principal)
    try:
        summary = get_military_service().commander_board_summary(principal=principal, packet_id=packet_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return summary.model_dump()


@military_router.post("/exposure")
async def military_record_exposure(
    body: RecordExposureRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_clinician_board_access(principal)
    deny_commander_diagnosis_detail(principal)
    try:
        saved = get_military_service().record_exposure(
            principal=principal, patient_ref=body.patient_ref, event=body.event
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return saved.model_dump()
