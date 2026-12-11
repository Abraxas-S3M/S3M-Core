"""Simulated hospital EHR → MEDX workbench launch (SMART subset, synthetic rehearsal)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from src.medical.workflow.dependencies import _ensure_workflow_enabled
from src.medical.workflow.hospital_launch.audit import redact_for_audit
from src.medical.workflow.hospital_launch.constants import IDP_COOKIE, SESSION_COOKIE, SYNTHETIC_LABEL
from src.medical.workflow.hospital_launch.service import HospitalLaunchService, get_hospital_launch_service
from src.medical.workflow.hospital_launch.model_review import (
    hospital_workbench_model_review_view,
    principal_for_hospital_model_review,
)
from src.medical.workflow.hospital_launch.views import (
    hospital_amended_report_view,
    hospital_case_correlation_view,
    hospital_follow_up_detail_view,
    hospital_follow_up_inbox_view,
    hospital_patient_responses_view,
    hospital_timeline_view,
    hospital_workbench_home,
)
from src.medical.workflow.models import ClinicianReviewAction
from src.medical.workflow.review_factory import get_demo_specialist_review_service
from src.medical.workflow.specialist_review_service import STABLE_ROUTE_DECISION_ID
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.rpm.service import get_rpm_service

hospital_launch_router = APIRouter(prefix="/hospital-launch/demo", tags=["MEDX Hospital Launch Demo"])


def _load_rpm_ui_strings(locale: str = "en") -> Dict[str, str]:
    import json
    from pathlib import Path

    from src.medical.patient_companion.locale import normalize_language

    lang = normalize_language(locale)
    root = Path(__file__).resolve().parents[2] / "configs" / "medical" / "i18n"
    path = root / f"rpm.{lang}.json"
    if not path.is_file():
        path = root / "rpm.en.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in (data or {}).items()}


class IdpLoginRequest(BaseModel):
    username: str = Field(min_length=3)
    password: str = Field(min_length=3)


class EhrLaunchRequest(BaseModel):
    iss: str = Field(default="https://ehr.sim.local/fhir")
    encounter_id: str = Field(min_length=3)
    patient_id: Optional[str] = None  # ignored — verified mapping only


class AuthorizeRequest(BaseModel):
    launch: str = Field(min_length=8)
    scope: str = Field(default="launch launch/patient launch/encounter openid fhirUser")


class ExchangeRequest(BaseModel):
    code: str = Field(min_length=8)


class SwitchEncounterRequest(BaseModel):
    encounter_id: str = Field(min_length=3)
    patient_id: Optional[str] = None  # ignored intentionally


class HospitalClinicianReviewRequest(BaseModel):
    action: ClinicianReviewAction
    expected_candidate_id: Optional[str] = Field(default=None, max_length=128)
    expected_candidate_revision: Optional[int] = Field(default=None, ge=1)
    expected_evidence_revision_id: str = Field(..., min_length=1, max_length=128)
    corrected_summary: Optional[str] = Field(default=None, max_length=4096)
    dismiss_reason: Optional[str] = Field(default=None, max_length=2048)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)


def _cookie_session(request: Request) -> Optional[str]:
    return (request.cookies.get(SESSION_COOKIE) or "").strip() or None


def _idp_session(request: Request) -> Optional[str]:
    return (request.cookies.get(IDP_COOKIE) or "").strip() or None


async def get_hospital_launch_principal(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
) -> tuple[MedxWorkflowPrincipal, Any]:
    session_id = _cookie_session(request)
    if not session_id:
        raise HTTPException(status_code=401, detail="hospital_session_required")
    principal, ctx = svc.resolve_principal(session_id)
    return principal, ctx


@hospital_launch_router.get("/status")
async def hospital_launch_status() -> Dict[str, Any]:
    return {
        "synthetic_label": SYNTHETIC_LABEL,
        "smart_subset": "EHR launch with iss+launch, authorize code exchange, launch/patient+encounter context",
        "standalone_medx_demo": "/medx-demo/",
        "simulated_ehr": "/medx-hospital-ehr/",
        "workbench": "/medx-hospital-workbench/",
    }


@hospital_launch_router.post("/idp/login")
async def hospital_idp_login(
    body: IdpLoginRequest,
    response: Response,
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
    _: None = Depends(_ensure_workflow_enabled),
) -> Dict[str, Any]:
    clinician_id = svc.verify_idp_credentials(username=body.username, password=body.password)
    idp_sid = svc.establish_idp_session(clinician_id)
    response.set_cookie(
        key=IDP_COOKIE,
        value=idp_sid,
        httponly=True,
        samesite="lax",
        max_age=28800,
    )
    return redact_for_audit({"ok": True, "clinician_id": clinician_id, "synthetic_label": SYNTHETIC_LABEL})


@hospital_launch_router.post("/ehr/launch")
async def hospital_ehr_launch(
    body: EhrLaunchRequest,
    request: Request,
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
    _: None = Depends(_ensure_workflow_enabled),
) -> Dict[str, Any]:
    idp_sid = _idp_session(request)
    if not idp_sid:
        raise HTTPException(status_code=401, detail="hospital_idp_session_required")
    clinician_id = svc.resolve_idp_session(idp_sid)
    if not clinician_id:
        raise HTTPException(status_code=401, detail="hospital_idp_session_expired")
    del body.patient_id
    return svc.create_ehr_launch(iss=body.iss, encounter_id=body.encounter_id, clinician_id=clinician_id)


@hospital_launch_router.post("/authorize")
async def hospital_authorize(
    body: AuthorizeRequest,
    request: Request,
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
    _: None = Depends(_ensure_workflow_enabled),
) -> Dict[str, Any]:
    idp_sid = _idp_session(request)
    if not idp_sid:
        raise HTTPException(status_code=401, detail="hospital_idp_session_required")
    clinician_id = svc.resolve_idp_session(idp_sid)
    if not clinician_id:
        raise HTTPException(status_code=401, detail="hospital_idp_session_expired")
    return svc.authorize_launch(
        launch_id=body.launch.strip(),
        clinician_id=clinician_id,
        requested_scopes=body.scope,
    )


@hospital_launch_router.post("/session/exchange")
async def hospital_exchange_session(
    body: ExchangeRequest,
    response: Response,
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
    _: None = Depends(_ensure_workflow_enabled),
) -> Dict[str, Any]:
    session_id, expires, ctx = svc.exchange_code_for_session(code=body.code.strip())
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        samesite="lax",
        max_age=28800,
    )
    return redact_for_audit(
        {
            "synthetic_label": SYNTHETIC_LABEL,
            "session_established": True,
            "expires_at": expires,
            "patient_id": ctx.patient_id,
            "site_id": ctx.site_id,
            "encounter_id": ctx.encounter_id,
            "redirect": "/medx-hospital-workbench/",
        }
    )


@hospital_launch_router.get("/session")
async def hospital_session(
    request: Request,
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
    _: None = Depends(_ensure_workflow_enabled),
) -> Dict[str, Any]:
    session_id = _cookie_session(request)
    if not session_id:
        raise HTTPException(status_code=401, detail="hospital_session_required")
    return svc.session_context(session_id)


@hospital_launch_router.post("/session/switch-encounter")
async def hospital_switch_encounter(
    body: SwitchEncounterRequest,
    request: Request,
    svc: HospitalLaunchService = Depends(get_hospital_launch_service),
    _: None = Depends(_ensure_workflow_enabled),
) -> Dict[str, Any]:
    session_id = _cookie_session(request)
    if not session_id:
        raise HTTPException(status_code=401, detail="hospital_session_required")
    return svc.switch_encounter(session_id, encounter_id=body.encounter_id, ignore_patient_id=body.patient_id)


@hospital_launch_router.get("/workbench/home")
async def hospital_workbench(
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_workbench_home(principal=principal, ctx=ctx)


@hospital_launch_router.get("/workbench/timeline")
async def hospital_workbench_timeline(
    request: Request,
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    del request  # patient_id query params intentionally ignored
    principal, ctx = launch_ctx
    return hospital_timeline_view(principal=principal, ctx=ctx)


@hospital_launch_router.get("/workbench/follow-up")
async def hospital_workbench_follow_up(
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_follow_up_inbox_view(principal=principal, ctx=ctx)


@hospital_launch_router.get("/workbench/amended-report")
async def hospital_workbench_amended_report(
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_amended_report_view(principal=principal, ctx=ctx)


@hospital_launch_router.get("/workbench/case-correlation")
async def hospital_workbench_case_correlation(
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_case_correlation_view(principal=principal, ctx=ctx)


@hospital_launch_router.get("/workbench/follow-up/obligations/{obligation_id}")
async def hospital_workbench_follow_up_obligation(
    obligation_id: str,
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_follow_up_detail_view(
        principal=principal, ctx=ctx, obligation_id=obligation_id
    )


@hospital_launch_router.get("/workbench/patient-responses")
async def hospital_workbench_patient_responses(
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_patient_responses_view(principal=principal, ctx=ctx)


@hospital_launch_router.get("/workbench/rpm")
async def hospital_workbench_rpm(
    language: str = "en",
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    patient_id = str(getattr(ctx, "patient_id", "") or "")
    panel = get_rpm_service().workbench_panel(
        patient_id=patient_id,
        owner_actor_id=principal.actor_id,
    )
    panel["ui_strings"] = _load_rpm_ui_strings(language)
    return panel


@hospital_launch_router.get("/workbench/model-review")
async def hospital_workbench_model_review(
    language: str = "en",
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    principal, ctx = launch_ctx
    return hospital_workbench_model_review_view(principal=principal, ctx=ctx, language=language)


@hospital_launch_router.post("/workbench/route-decisions/{route_decision_id}/review")
async def hospital_workbench_submit_review(
    route_decision_id: str,
    body: HospitalClinicianReviewRequest,
    launch_ctx: tuple[MedxWorkflowPrincipal, Any] = Depends(get_hospital_launch_principal),
) -> Dict[str, Any]:
    if route_decision_id != STABLE_ROUTE_DECISION_ID:
        raise HTTPException(status_code=404, detail="route_decision_not_available_in_hospital_workbench")
    principal, _ctx = launch_ctx
    svc = get_demo_specialist_review_service()
    return svc.submit_review_command(
        principal=principal_for_hospital_model_review(principal),
        route_decision_id=route_decision_id,
        action=body.action,
        expected_candidate_id=body.expected_candidate_id,
        expected_candidate_revision=body.expected_candidate_revision,
        expected_evidence_revision_id=body.expected_evidence_revision_id,
        corrected_summary=body.corrected_summary,
        dismiss_reason=body.dismiss_reason,
        idempotency_key=body.idempotency_key,
        follow_up=None,
    )


@hospital_launch_router.post("/session/logout")
async def hospital_logout(response: Response) -> Dict[str, str]:
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(IDP_COOKIE)
    return {"status": "logged_out"}
# MX-03 convention export
router = hospital_launch_router
