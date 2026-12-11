"""MEDX health status reports API — synthetic patients and aggregate command views."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.reports.authz import (
    require_executive_reader,
    require_patient_report_scope,
    require_report_clinician,
)
from src.medical.reports.k_anonymity import apply_k_anonymity
from src.medical.reports.models import (
    ExecutiveReportRequest,
    PatientStatusGenerateRequest,
    ReportApprovalRequest,
    StoredReport,
)
from src.medical.reports.service import ReportApprovalRequiredError, get_reports_service, reset_reports_service_cache
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

reports_router = APIRouter(prefix="/reports", tags=["MEDX Health Reports"])
router = reports_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


class ClinicianPanelRequest(BaseModel):
    patient_id: str
    overdue_results: int = 0
    rpm_exceptions: int = 0
    pre_visit_note: str = Field(default="Synthetic pre-visit brief.")


@reports_router.post("/patient-status", response_model=StoredReport)
async def create_patient_status_report(
    req: PatientStatusGenerateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> StoredReport:
    _ensure_api_enabled()
    require_report_clinician(principal)
    return get_reports_service().generate_patient_status(
        principal=principal,
        req=req,
        patient_id=req.patient_id,
    )


@reports_router.post("/patient-status/{report_id}/approve", response_model=StoredReport)
async def approve_patient_status_report(
    report_id: str,
    req: ReportApprovalRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> StoredReport:
    _ensure_api_enabled()
    require_report_clinician(principal)
    report = get_reports_service().get_report(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report_not_found")
    try:
        return get_reports_service().approve_patient_report(
            principal=principal,
            report_id=report_id,
            req=req,
            patient_id=report.patient_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report_not_found") from exc


@reports_router.get("/patient-status/{report_id}/release")
async def release_patient_status_report(
    report_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    report = get_reports_service().get_report(report_id)
    if report is None or report.patient_id is None:
        raise HTTPException(status_code=404, detail="report_not_found")
    require_patient_report_scope(principal, report.patient_id)
    try:
        released = get_reports_service().release_patient_report(report_id=report_id)
    except ReportApprovalRequiredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "report_id": released.report_id,
        "release_status": released.release_status.value,
        "localized": {k: v.model_dump() for k, v in released.localized.items()},
    }


@reports_router.get("/patient-status/{report_id}/html", response_class=HTMLResponse)
async def patient_status_html(
    report_id: str,
    locale: str = "en",
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> HTMLResponse:
    _ensure_api_enabled()
    report = get_reports_service().get_report(report_id)
    if report is None or report.patient_id is None:
        raise HTTPException(status_code=404, detail="report_not_found")
    require_patient_report_scope(principal, report.patient_id)
    try:
        get_reports_service().release_patient_report(report_id=report_id)
    except ReportApprovalRequiredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    body = report.html_ar if locale == "ar" else report.html_en
    return HTMLResponse(content=body)


@reports_router.post("/clinician-panel", response_model=StoredReport)
async def create_clinician_panel_report(
    req: ClinicianPanelRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> StoredReport:
    _ensure_api_enabled()
    require_report_clinician(principal)
    return get_reports_service().generate_clinician_panel(
        principal=principal,
        patient_id=req.patient_id,
        patient_ref=req.patient_id,
        overdue_results=req.overdue_results,
        rpm_exceptions=req.rpm_exceptions,
        pre_visit_note=req.pre_visit_note,
    )


@reports_router.post("/executive", response_model=StoredReport)
async def create_executive_report(
    req: ExecutiveReportRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> StoredReport:
    _ensure_api_enabled()
    require_executive_reader(principal)
    return get_reports_service().generate_executive_report(principal=principal, req=req)


@reports_router.post("/executive/k-anonymity/preview")
async def preview_k_anonymity(
    req: ExecutiveReportRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_executive_reader(principal)
    published, suppressed = apply_k_anonymity(req.unit_buckets)
    return {"published": published, "suppressed_cells": suppressed, "k": 11}


@reports_router.post("/demo/reset")
async def reset_reports_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, str]:
    _ensure_api_enabled()
    require_report_clinician(principal)
    reset_reports_service_cache()
    return {"reset": "true"}
