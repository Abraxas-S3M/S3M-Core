"""Patient consent dashboard API — synthetic grants, access log, FHIR Consent export."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from src.medical.access_lifecycle.consent_service import get_medx_consent_service
from src.medical.patient_companion.follow_up_access import assert_patient_actor
from src.medical.platform_hooks import require_consent, t
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/consent", tags=["MEDX Consent"])
_STATIC = Path(__file__).resolve().parents[1] / "medical" / "access_lifecycle" / "static" / "consent"


class ConsentGrantCreateRequest(BaseModel):
    grantee_type: str = Field(..., min_length=1, max_length=32)
    grantee_ref: str = Field(..., min_length=1, max_length=128)
    categories: List[str] = Field(..., min_length=1)
    purposes: List[str] = Field(..., min_length=1)
    valid_to: Optional[str] = Field(default=None, max_length=64)


@router.get("/dashboard", response_class=HTMLResponse)
async def consent_dashboard_page() -> FileResponse:
    index = _STATIC / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=404, detail="consent_dashboard_missing")
    return FileResponse(index, media_type="text/html; charset=utf-8")


@router.get("/consent.js")
async def consent_dashboard_js() -> FileResponse:
    path = _STATIC / "consent.js"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="consent_js_missing")
    return FileResponse(path, media_type="application/javascript; charset=utf-8")


@router.get("/consent.css")
async def consent_dashboard_css() -> FileResponse:
    path = _STATIC / "consent.css"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="consent_css_missing")
    return FileResponse(path, media_type="text/css; charset=utf-8")


@router.get("/strings")
async def consent_ui_strings(locale: str = Query("en", max_length=16)) -> Dict[str, str]:
    keys = [
        "page_title",
        "banner",
        "grants_heading",
        "access_log_heading",
        "add_grant",
        "revoke",
        "grantee_ref",
        "grantee_type",
        "categories",
        "purposes",
        "valid_to",
        "no_grants",
        "no_access_log",
        "language_label",
        "submit_grant",
        "refresh",
        "synthetic_label",
    ]
    return {k: t(k, locale, domain="consent") for k in keys}


@router.get("/grants")
async def list_consent_grants(
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    assert_patient_actor(principal, patient_id)
    svc = get_medx_consent_service()
    return {
        "patient_ref": patient_id,
        "grants": await asyncio.to_thread(svc.list_grants, patient_id),
        "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
    }


@router.post("/grants")
async def create_consent_grant(
    patient_id: str = Query(..., min_length=1),
    req: ConsentGrantCreateRequest = ...,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    assert_patient_actor(principal, patient_id)
    svc = get_medx_consent_service()
    try:
        grant = await asyncio.to_thread(
            svc.create_grant,
            patient_ref=patient_id,
            issuer_patient_actor_id=principal.actor_id,
            grantee_type=req.grantee_type,
            grantee_ref=req.grantee_ref,
            categories=req.categories,
            purposes=req.purposes,
            valid_to=req.valid_to,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"grant": grant}


@router.post("/grants/{grant_id}/revoke")
async def revoke_consent_grant(
    grant_id: str,
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    assert_patient_actor(principal, patient_id)
    svc = get_medx_consent_service()
    try:
        grant = await asyncio.to_thread(
            svc.revoke_grant,
            grant_id=grant_id,
            patient_ref=patient_id,
            issuer_patient_actor_id=principal.actor_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"grant": grant}


@router.get("/access-log")
async def consent_access_log(
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    assert_patient_actor(principal, patient_id)
    svc = get_medx_consent_service()
    return {
        "patient_ref": patient_id,
        "entries": await asyncio.to_thread(svc.list_access_log, patient_id),
    }


@router.get("/grants/{grant_id}/fhir")
async def consent_fhir_export(
    grant_id: str,
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    assert_patient_actor(principal, patient_id)
    svc = get_medx_consent_service()
    try:
        bundle = await asyncio.to_thread(svc.fhir_consent_export, grant_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    patient_ref = f"Patient/{patient_id}"
    if (bundle.get("patient") or {}).get("reference") != patient_ref:
        raise HTTPException(status_code=404, detail="grant_patient_mismatch")
    return bundle


@router.get("/protected/access-check")
@require_consent("clinical", "treatment")
async def consent_protected_access_check(
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Demo endpoint guarded by require_consent — mirrors modules using the platform hook."""
    return {
        "allowed": True,
        "patient_ref": patient_id,
        "accessor": principal.actor_id,
        "synthetic_label": "DRAFT — clinician review required",
    }
