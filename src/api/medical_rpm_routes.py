"""RPM API — synthetic wearables ingest, workbench panel, billing documentation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.rpm.devices import AdapterKind
from src.medical.rpm.service import get_rpm_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.regulatory.boundary import RegulatoryBoundaryError, require_device_candidate_allowed
from src.medical.workflow.principal import MedxWorkflowPrincipal

rpm_router = APIRouter(prefix="/rpm", tags=["MEDX Remote Patient Monitoring"])
router = rpm_router  # MX-03 convention: every medical_*_routes.py exports `router`

_I18N_ROOT = Path(__file__).resolve().parents[2] / "configs" / "medical" / "i18n"


def _load_i18n(locale: str) -> Dict[str, str]:
    path = _I18N_ROOT / f"rpm.{locale}.json"
    if not path.is_file():
        path = _I18N_ROOT / "rpm.en.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in (data or {}).items()}


def _require_patient_grant(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if patient_id not in principal.patient_grants and principal.patient_grants:
        raise HTTPException(status_code=403, detail="patient_grant_required")


def _require_read(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="read_capability_required")


class RegisterDeviceRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    manufacturer: str = Field(..., min_length=1, max_length=128)
    model: str = Field(..., min_length=1, max_length=128)
    serial_number: str = Field(..., min_length=1, max_length=128)


class IngestPayloadRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    device_id: str = Field(..., min_length=1, max_length=128)
    adapter_kind: str = Field(..., min_length=1, max_length=64)
    payload: Dict[str, Any] = Field(default_factory=dict)
    owner_actor_id: str = Field(default="care-team-coordinator", min_length=1, max_length=128)


class ManagementMinutesRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    minutes: int = Field(..., ge=1, le=240)
    recorded_at: str = Field(..., min_length=10, max_length=40)
    note: str = Field(default="", max_length=512)


class SnoozeRequest(BaseModel):
    patient_id: str = Field(..., min_length=1, max_length=128)
    program_key: str = Field(..., min_length=1, max_length=64)
    hours: int = Field(..., ge=1, le=168)
    reason: str = Field(..., min_length=1, max_length=256)


@rpm_router.get("/i18n")
async def rpm_i18n(locale: str = "en") -> Dict[str, str]:
    loc = "ar" if locale.lower().startswith("ar") else "en"
    return _load_i18n(loc)


@rpm_router.post("/devices")
async def rpm_register_device(
    body: RegisterDeviceRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_read(principal)
    _require_patient_grant(principal, body.patient_id)
    return get_rpm_service().register_device(
        patient_id=body.patient_id,
        manufacturer=body.manufacturer,
        model=body.model,
        serial_number=body.serial_number,
    )


@rpm_router.post("/ingest")
async def rpm_ingest(
    body: IngestPayloadRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_read(principal)
    _require_patient_grant(principal, body.patient_id)
    try:
        require_device_candidate_allowed("rpm")
    except RegulatoryBoundaryError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    try:
        kind = AdapterKind(body.adapter_kind)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid_adapter_kind") from exc
    return get_rpm_service().ingest_adapter_payload(
        patient_id=body.patient_id,
        device_id=body.device_id,
        adapter_kind=kind,
        payload=body.payload,
        owner_actor_id=body.owner_actor_id,
    )


@rpm_router.get("/workbench/panel")
async def rpm_workbench_panel(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_read(principal)
    _require_patient_grant(principal, patient_id)
    panel = get_rpm_service().workbench_panel(patient_id=patient_id)
    panel["ui_strings"] = _load_i18n("en")
    return panel


@rpm_router.get("/companion/devices")
async def rpm_companion_devices(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_read(principal)
    _require_patient_grant(principal, patient_id)
    payload = get_rpm_service().companion_devices(patient_id=patient_id)
    payload["ui_strings"] = _load_i18n("en")
    return payload


@rpm_router.get("/billing/summary")
async def rpm_billing_summary(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_read(principal)
    _require_patient_grant(principal, patient_id)
    return get_rpm_service().billing_summary(patient_id=patient_id)


@rpm_router.post("/billing/management-minutes")
async def rpm_management_minutes(
    body: ManagementMinutesRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="review_capability_required")
    _require_patient_grant(principal, body.patient_id)
    return get_rpm_service().record_management_time(
        patient_id=body.patient_id,
        minutes=body.minutes,
        actor_id=principal.actor_id,
        recorded_at=body.recorded_at,
        note=body.note,
    )


@rpm_router.post("/alerts/snooze")
async def rpm_snooze_alerts(
    body: SnoozeRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="review_capability_required")
    _require_patient_grant(principal, body.patient_id)
    try:
        return get_rpm_service().snooze(
            patient_id=body.patient_id,
            program_key=body.program_key,
            hours=body.hours,
            reason=body.reason,
            actor_id=principal.actor_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
