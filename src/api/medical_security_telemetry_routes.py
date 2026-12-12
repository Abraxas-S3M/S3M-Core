"""MEDX security telemetry, incidents, and disclosure accounting API (MX-43)."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.disclosure_accounting.models import RecordDisclosureRequest
from src.medical.disclosure_accounting.service import get_disclosure_accounting_service
from src.medical.incidents.models import OpenIncidentRequest
from src.medical.incidents.service import get_incident_service
from src.medical.security_events.bootstrap import install_security_telemetry
from src.medical.security_events.integration import on_identity_auth
from src.medical.security_events.siem.exporter import captured_exports, reset_captured_exports
from src.medical.security_events.store import get_security_event_store
from src.medical.security_telemetry.authz import require_security_operator
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/security_telemetry", tags=["MEDX Security Telemetry"])


class SyntheticAuthEventRequest(BaseModel):
    """Engineering-only identity event injector until MX-41 wires real IdP flows."""

    activity: str = Field(
        ...,
        description="login_success, login_failure, mfa_failure, break_glass",
    )
    actor_id: str
    success: bool = False
    tenant_id: str = "synthetic-tenant"


@router.on_event("startup")
async def _startup_telemetry() -> None:
    install_security_telemetry()


@router.get("/health")
async def security_telemetry_health() -> Dict[str, Any]:
    verify = get_security_event_store().verify_chain()
    return {
        "status": "ok",
        "draft_notice": "DRAFT — clinician review required",
        "chain_ok": verify["ok"],
        "last_seq": verify.get("last_seq", 0),
    }


@router.get("/events")
async def list_security_events(
    after_seq: int = 0,
    limit: int = 100,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_security_operator(principal)
    events = get_security_event_store().list_since(after_seq, limit=min(limit, 500))
    return {
        "draft_notice": "DRAFT — clinician review required",
        "items": [e.model_dump(mode="json") for e in events],
    }


@router.post("/events/synthetic/auth")
async def synthetic_identity_event(
    body: SyntheticAuthEventRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_security_operator(principal)
    on_identity_auth(
        activity=body.activity,
        actor_id=body.actor_id,
        tenant_id=body.tenant_id,
        success=body.success,
    )
    return {"recorded": True, "draft_notice": "DRAFT — clinician review required"}


@router.get("/siem/captured")
async def siem_captured_exports(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Engineering endpoint — last fake SIEM captures (pytest also reads in-process buffer)."""
    require_security_operator(principal)
    return {"items": captured_exports()}


@router.post("/siem/captured/reset")
async def siem_reset_captured(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, str]:
    require_security_operator(principal)
    reset_captured_exports()
    return {"status": "reset"}


@router.post("/incidents")
async def open_incident(
    body: OpenIncidentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_security_operator(principal)
    incident = get_incident_service().open_incident(body)
    return incident.model_dump(mode="json")


@router.get("/incidents/{incident_id}")
async def get_incident(
    incident_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_security_operator(principal)
    incident = get_incident_service().get(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident_not_found")
    return incident.model_dump(mode="json")


@router.post("/disclosures")
async def record_disclosure(
    body: RecordDisclosureRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_security_operator(principal)
    record = get_disclosure_accounting_service().record(body)
    return record.model_dump(mode="json")


@router.get("/disclosures/report")
async def disclosure_report(
    patient_ref: str,
    tenant_id: str = "synthetic-tenant",
    window_years: int = 6,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    require_security_operator(principal)
    report = get_disclosure_accounting_service().patient_report(
        tenant_id=tenant_id,
        patient_ref=patient_ref,
        window_years=window_years,
    )
    return report.model_dump(mode="json")
