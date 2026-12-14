"""Telehealth API — virtual visits, media tokens, compliance, and static clinician/patient rooms."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.medical.platform_hooks import grant_consent, require_consent, t
from src.medical.telehealth.models import VisitType
from src.medical.telehealth.errors import RecordingConsentError
from src.medical.telehealth.service import TelehealthService, get_telehealth_service
from src.medical.telehealth.media_url import media_provider_name, resolve_livekit_public_wss_url
from src.medical.telehealth.participant_auth import resolve_visit_join_identity
from src.medical.telehealth.visits import VisitLifecycleError
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/telehealth", tags=["MEDX Telehealth"])

_STATIC = Path(__file__).resolve().parents[1] / "medical" / "telehealth" / "static"


class LaunchFromPetRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1, max_length=128)
    patient_id: str = Field(..., min_length=1, max_length=128)
    clinician_id: str = Field(..., min_length=1, max_length=128)
    visit_type: VisitType = VisitType.VIDEO
    pet_patient_id: Optional[str] = None
    pet_fact_refs: List[str] = Field(default_factory=list)
    compliance_context: Dict[str, Any] = Field(default_factory=dict)
    evaluation_date: str = Field(default="2026-12-31", min_length=10, max_length=10)


class PrevisitRequest(BaseModel):
    responses: Dict[str, str] = Field(default_factory=dict)


class JoinTokenRequest(BaseModel):
    ttl_seconds: int = Field(default=600, ge=60, le=3600)


class ConsentGrantRequest(BaseModel):
    tenant_id: str
    subject_id: str
    category: str
    purpose: str
    granted_by: Optional[str] = None


class ComplianceCheckRequest(BaseModel):
    evaluation_date: str
    jurisdiction: str = "US"
    visit_type: VisitType
    context: Dict[str, Any] = Field(default_factory=dict)


class SignOffRequest(BaseModel):
    clinician_id: str = Field(..., min_length=1, max_length=128)
    locale: str = "en"


class VisitNoteEditRequest(BaseModel):
    edits: Dict[str, str] = Field(default_factory=dict)


class VisitNoteSignOffRequest(BaseModel):
    clinician_id: str = Field(..., min_length=1, max_length=128)


def _svc() -> TelehealthService:
    return get_telehealth_service()


@router.post("/visits/launch-from-pet")
async def launch_from_pet(body: LaunchFromPetRequest) -> Dict[str, Any]:
    return _svc().launch_from_evidence_twin(**body.model_dump())


@router.get("/visits/{visit_id}")
async def get_visit(visit_id: str) -> Dict[str, Any]:
    visit = _svc()._store.get_visit(visit_id)  # noqa: SLF001 — read-only surface
    if visit is None:
        raise HTTPException(status_code=404, detail="visit_not_found")
    return visit.model_dump()


@router.post("/visits/{visit_id}/previsit")
async def save_previsit(visit_id: str, body: PrevisitRequest) -> Dict[str, Any]:
    q = _svc()._previsit.save_questionnaire(visit_id, body.responses)  # noqa: SLF001
    return q.model_dump()


@router.post("/visits/{visit_id}/brief")
async def draft_brief(visit_id: str) -> Dict[str, Any]:
    visit = _svc()._store.get_visit(visit_id)  # noqa: SLF001
    if visit is None:
        raise HTTPException(status_code=404, detail="visit_not_found")
    brief = _svc()._previsit.draft_visit_brief(visit)  # noqa: SLF001
    return brief.model_dump()


@router.post("/visits/{visit_id}/join-token")
async def issue_join_token(
    visit_id: str,
    body: JoinTokenRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    visit = _svc()._store.get_visit(visit_id)  # noqa: SLF001
    if visit is None:
        raise HTTPException(status_code=404, detail="visit_not_found")
    identity = resolve_visit_join_identity(visit, principal)
    try:
        token = _svc().join_token(
            visit_id,
            participant_identity=identity.participant_identity,
            ttl_seconds=body.ttl_seconds,
            audit_actor=principal.actor_id,
        )
    except VisitLifecycleError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        media_url = resolve_livekit_public_wss_url()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "token": token.token,
        "room_name": token.room_name,
        "expires_at": token.expires_at,
        "ttl_seconds": token.ttl_seconds,
        "participant_identity": token.participant_identity,
        "media_url": media_url,
        "provider": media_provider_name(),
    }


@router.post("/visits/{visit_id}/ambient/transcribe")
async def ambient_transcribe_and_draft(
    visit_id: str,
    tenant_id: str,
    patient_id: str,
    speaker_labels: bool = False,
    retention_seconds: int = 0,
    audio: UploadFile = File(...),
) -> Dict[str, Any]:
    """Local transcription + cited SOAP draft; recording consent enforced in service layer."""
    payload = await audio.read()
    if len(payload) > 32 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="audio_too_large")
    try:
        return _svc().ambient_transcribe_and_draft(
            visit_id,
            payload,
            tenant_id=tenant_id,
            patient_id=patient_id,
            speaker_labels=speaker_labels,
            retention_seconds=retention_seconds,
        )
    except RecordingConsentError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/visits/{visit_id}/ambient/note")
async def get_ambient_visit_note(visit_id: str) -> Dict[str, Any]:
    note = _svc()._visit_notes.get(visit_id)  # noqa: SLF001
    if note is None:
        raise HTTPException(status_code=404, detail="visit_note_not_found")
    return note.model_dump()


@router.post("/visits/{visit_id}/ambient/note/edit")
async def edit_ambient_visit_note(visit_id: str, body: VisitNoteEditRequest) -> Dict[str, Any]:
    try:
        note = _svc()._visit_notes.apply_clinician_edits(visit_id, body.edits)  # noqa: SLF001
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return note.model_dump()


@router.post("/visits/{visit_id}/ambient/note/sign-off")
async def sign_off_ambient_visit_note(visit_id: str, body: VisitNoteSignOffRequest) -> Dict[str, Any]:
    try:
        note = _svc()._visit_notes.clinician_sign_off(  # noqa: SLF001
            visit_id, clinician_id=body.clinician_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return note.model_dump()


@router.post("/visits/{visit_id}/recording/start")
@require_consent("recording", "treatment")
async def start_recording(
    visit_id: str,
    tenant_id: str,
    patient_id: str,
) -> Dict[str, Any]:
    try:
        return _svc().start_recording(visit_id, tenant_id=tenant_id, patient_id=patient_id)
    except RecordingConsentError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except VisitLifecycleError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/visits/{visit_id}/complete")
async def complete_visit(visit_id: str) -> Dict[str, Any]:
    try:
        return _svc().complete_visit(visit_id)
    except VisitLifecycleError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/compliance/evaluate")
async def evaluate_compliance(body: ComplianceCheckRequest) -> Dict[str, Any]:
    from src.medical.telehealth.compliance_rules import evaluate_compliance as eval_rules

    results = eval_rules(
        evaluation_date=body.evaluation_date,
        jurisdiction=body.jurisdiction,
        visit_type=body.visit_type,
        context=body.context,
    )
    return {"results": [r.model_dump() for r in results]}


@router.post("/consent/grant")
async def consent_grant(body: ConsentGrantRequest) -> Dict[str, str]:
    grant_consent(**body.model_dump())
    return {"status": "granted"}


@router.post("/visits/{visit_id}/avs/sign-off")
async def avs_sign_off(visit_id: str, body: SignOffRequest) -> Dict[str, Any]:
    try:
        avs = _svc()._after.clinician_sign_off(  # noqa: SLF001
            visit_id, locale=body.locale, clinician_id=body.clinician_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return avs.model_dump()


@router.post("/visits/{visit_id}/avs/release")
async def avs_release(visit_id: str, locale: str = "en") -> Dict[str, Any]:
    try:
        avs = _svc()._after.release_to_patient(visit_id, locale=locale)  # noqa: SLF001
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return avs.model_dump()


@router.get("/i18n/{key}")
async def i18n_lookup(key: str, locale: str = "en") -> Dict[str, str]:
    return {"key": key, "locale": locale, "text": t(key, locale)}


@router.get("/ui/clinician/{visit_id}")
async def clinician_room_page(visit_id: str) -> FileResponse:
    path = _STATIC / "clinician_room.html"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="ui_missing")
    return FileResponse(path)


@router.get("/ui/patient/{visit_id}")
async def patient_join_page(visit_id: str) -> FileResponse:
    path = _STATIC / "patient_join.html"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="ui_missing")
    return FileResponse(path)


@router.get("/static/{asset_name}")
async def telehealth_static(asset_name: str) -> FileResponse:
    if ".." in asset_name or "/" in asset_name:
        raise HTTPException(status_code=400, detail="invalid_asset")
    path = _STATIC / asset_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="not_found")
    return FileResponse(path)
