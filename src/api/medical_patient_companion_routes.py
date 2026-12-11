"""MEDX patient companion routes — fixture-scoped synthetic session, server-bound patient grants."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.medical_models import (
    PatientCompanionLanguagePreferenceRequest,
    PatientCompanionOutboundMessageCreate,
    PatientCompanionSimulatedDeliveryRequest,
    PatientCompanionTemplateApproveRequest,
)
from src.medical.patient_companion.binding import resolve_verified_binding
from src.medical.patient_companion.models import ClinicianReviewRequest, ContributionSubmitRequest
from src.medical.patient_companion.messaging_service import get_patient_messaging_service
from src.medical.patient_companion.service import get_patient_companion_service
from src.medical.workflow.capabilities import MedxCapability
from src.api.medical_consent_routes import router as consent_router
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

patient_companion_router = APIRouter(
    prefix="/patient-companion",
    tags=["MEDX Patient Companion"],
)

patient_companion_router.include_router(consent_router)


@patient_companion_router.get("/demo/session")
async def patient_companion_session(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    service = get_patient_companion_service()
    return await asyncio.to_thread(service.session_payload, principal)


@patient_companion_router.get("/demo/contributions")
async def patient_companion_list(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> List[Dict[str, Any]]:
    service = get_patient_companion_service()
    return await asyncio.to_thread(service.list_contributions, principal)


@patient_companion_router.get("/demo/contributions/{contribution_id}")
async def patient_companion_detail(
    contribution_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    service = get_patient_companion_service()
    return await asyncio.to_thread(service.get_contribution, principal, contribution_id=contribution_id)


@patient_companion_router.post("/demo/contributions")
async def patient_companion_submit(
    req: ContributionSubmitRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    service = get_patient_companion_service()
    return await asyncio.to_thread(service.submit, principal, req)


@patient_companion_router.get("/demo/clinician/contributions")
async def clinician_companion_list(
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> List[Dict[str, Any]]:
    service = get_patient_companion_service()
    try:
        return await asyncio.to_thread(service.clinician_list, principal, patient_id=patient_id)
    except HTTPException:
        raise


@patient_companion_router.post("/demo/clinician/revisions/{revision_id}/review")
async def clinician_companion_review(
    revision_id: str,
    body: ClinicianReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    service = get_patient_companion_service()
    return await asyncio.to_thread(
        service.clinician_review, principal, revision_id=revision_id, body=body
    )


def _require_clinician_fixture(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")


@patient_companion_router.post("/demo/messages/seed-demo06")
async def patient_companion_seed_bilingual_fixture(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_clinician_fixture(principal)
    return await asyncio.to_thread(get_patient_messaging_service().seed_demo06_fixture)


@patient_companion_router.get("/demo/messages/inbox")
async def patient_companion_message_inbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    obligation_id: str | None = None,
) -> Dict[str, Any]:
    binding = resolve_verified_binding(principal)
    return await asyncio.to_thread(
        get_patient_messaging_service().patient_companion_inbox,
        patient_id=binding.patient_id,
        obligation_id=obligation_id,
    )


@patient_companion_router.post("/demo/messages/language-preference")
async def patient_companion_set_language(
    req: PatientCompanionLanguagePreferenceRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    binding = resolve_verified_binding(principal)
    return await asyncio.to_thread(
        get_patient_messaging_service().set_language_preference,
        patient_id=binding.patient_id,
        language=req.language,
    )


@patient_companion_router.post("/demo/messages/{message_id}/deliver-simulated")
async def patient_companion_simulated_delivery(
    message_id: str,
    req: PatientCompanionSimulatedDeliveryRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    binding = resolve_verified_binding(principal)
    return await asyncio.to_thread(
        get_patient_messaging_service().simulate_delivery,
        message_id=message_id,
        delivery_key=req.delivery_key,
        patient_id=binding.patient_id,
        language_preference=req.language_preference,
    )


@patient_companion_router.get("/demo/messages/{message_id}/deliveries")
async def patient_companion_delivery_history(
    message_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    resolve_verified_binding(principal)
    history = await asyncio.to_thread(
        get_patient_messaging_service().replay_delivery_history, message_id
    )
    return {"message_id": message_id, "deliveries": history}


@patient_companion_router.post("/demo/clinician/messages/outbound")
async def patient_companion_create_outbound(
    patient_id: str,
    req: PatientCompanionOutboundMessageCreate,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.binding import assert_patient_scope

    _require_clinician_fixture(principal)
    assert_patient_scope(principal, patient_id)
    return await asyncio.to_thread(
        get_patient_messaging_service().create_outbound_message,
        patient_id=patient_id,
        episode_id=req.episode_id,
        template_version_id=req.template_version_id,
        information_request_id=req.information_request_id,
    )


@patient_companion_router.post("/demo/clinician/templates/{template_version_id}/approve")
async def patient_companion_approve_template(
    template_version_id: str,
    req: PatientCompanionTemplateApproveRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_clinician_fixture(principal)
    return await asyncio.to_thread(
        get_patient_messaging_service().approve_template_version,
        template_version_id=template_version_id,
        approving_role=req.approving_role,
    )


@patient_companion_router.get("/demo/clinician/workbench")
async def patient_companion_clinician_workbench(
    obligation_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.patient_companion.binding import assert_patient_scope

    _require_clinician_fixture(principal)
    bundle = await asyncio.to_thread(
        get_patient_messaging_service().clinician_workbench, obligation_id=obligation_id
    )
    patient_id = str((bundle.get("obligation") or {}).get("patient_id") or "")
    if patient_id:
        assert_patient_scope(principal, patient_id)
    return bundle
# MX-03 convention export
router = patient_companion_router
