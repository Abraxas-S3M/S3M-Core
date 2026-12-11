"""Redacted patient-facing views — exclude clinician notes and model output."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.research_lab.firewall import strip_research_keys_from_view
from src.medical.patient_companion.follow_up_domain_models import (
    InformationRequest,
    InformationRequestStatus,
    PatientResponse,
    PatientResponseStatus,
    PatientVisiblePhase,
    SharingConsentGrant,
)


def patient_visible_phase(
    request: InformationRequest,
    responses: List[PatientResponse],
) -> PatientVisiblePhase:
    if request.status == InformationRequestStatus.WITHDRAWN:
        return PatientVisiblePhase.RECEIVED
    active = [r for r in responses if r.status != PatientResponseStatus.SUPERSEDED]
    if not active:
        return PatientVisiblePhase.RECEIVED
    latest = max(active, key=lambda r: (r.response_revision, r.submitted_at))
    if latest.status == PatientResponseStatus.RECORDED:
        return PatientVisiblePhase.RECORDED
    return PatientVisiblePhase.UNDER_REVIEW


def redact_request_for_patient(request: InformationRequest, responses: List[PatientResponse]) -> Dict[str, Any]:
    phase = patient_visible_phase(request, responses)
    return {
        "request_id": request.request_id,
        "obligation_id": request.obligation_id,
        "patient_visible_wording": request.patient_visible_wording,
        "preferred_locale": request.preferred_locale,
        "locale_wordings": dict(request.locale_wordings or {}),
        "permitted_response_type": request.permitted_response_type.value,
        "due_at": request.due_at,
        "request_version": request.version,
        "status": request.status.value,
        "patient_phase": phase.value,
        "can_respond": request.status == InformationRequestStatus.ACTIVE
        and phase in (PatientVisiblePhase.RECEIVED, PatientVisiblePhase.UNDER_REVIEW),
    }


def redact_response_for_patient(response: PatientResponse) -> Dict[str, Any]:
    return {
        "response_id": response.response_id,
        "request_id": response.request_id,
        "response_revision": response.response_revision,
        "body": response.body,
        "language": response.language,
        "status": response.status.value,
        "submitted_at": response.submitted_at,
    }


def patient_companion_home(
    *,
    patient_id: str,
    requests: List[InformationRequest],
    responses_by_request: Dict[str, List[PatientResponse]],
    grants: List[SharingConsentGrant],
) -> Dict[str, Any]:
    items = []
    for req in requests:
        resp = responses_by_request.get(req.request_id, [])
        items.append(
            {
                "request": redact_request_for_patient(req, resp),
                "responses": [redact_response_for_patient(r) for r in resp if r.status != PatientResponseStatus.SUPERSEDED],
            }
        )
    payload = {
        "patient_id": patient_id,
        "information_requests": items,
        "sharing_consents": [
            {
                "scope": g.scope.value,
                "purpose": g.purpose,
                "grant_version": g.grant_version,
                "effective_at": g.effective_at,
                "active": g.revoked_at is None,
            }
            for g in grants
        ],
    }
    return strip_research_keys_from_view(payload)


def clinician_request_bundle(
    request: InformationRequest,
    responses: List[PatientResponse],
    *,
    reconsideration_required: bool,
) -> Dict[str, Any]:
    return {
        "request": request.to_dict(),
        "responses": [r.to_dict() for r in responses],
        "reconsideration_required": reconsideration_required,
    }
