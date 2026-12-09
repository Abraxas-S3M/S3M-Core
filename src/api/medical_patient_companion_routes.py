"""MEDX patient companion routes — fixture-scoped synthetic session, server-bound patient grants."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query

from src.medical.patient_companion.models import ClinicianReviewRequest, ContributionSubmitRequest
from src.medical.patient_companion.service import get_patient_companion_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

patient_companion_router = APIRouter(
    prefix="/patient-companion",
    tags=["MEDX Patient Companion"],
)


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