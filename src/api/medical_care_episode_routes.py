"""Care episode API — additive grouping overlay for MEDX workbench."""

from __future__ import annotations

from typing import Any, Dict, Optional, Set

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.care_episode.constants import DEMO06_IMAGING_EPISODE_ID, DEMO06_PATIENT_ID
from src.medical.care_episode.demo_imaging_episode import ImagingFollowUpEpisodeDemo
from src.medical.care_episode.service import clear_care_episode_service_cache, get_care_episode_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

care_episode_router = APIRouter(prefix="/care-episodes", tags=["MEDX Care Episodes"])


class ReverseLinkRequest(BaseModel):
    rationale: str = Field(..., min_length=1, max_length=512)


class ConfirmLinkRequest(BaseModel):
    note: str = Field(default="", max_length=256)


def _demo() -> ImagingFollowUpEpisodeDemo:
    return ImagingFollowUpEpisodeDemo(episodes=get_care_episode_service())


@care_episode_router.post("/demo06/reset")
async def care_episode_demo06_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return _demo().reset()


@care_episode_router.post("/demo06/sync")
async def care_episode_demo06_sync(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return _demo().sync_from_demo06_state()


@care_episode_router.get("/demo06/timeline")
async def care_episode_demo06_timeline(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_care_episode_service().timeline(DEMO06_IMAGING_EPISODE_ID)


@care_episode_router.get("/demo06/timeline/at-checkpoint/{checkpoint_id}")
async def care_episode_demo06_timeline_at_checkpoint(
    checkpoint_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    try:
        return get_care_episode_service().timeline_at_case_checkpoint(
            DEMO06_IMAGING_EPISODE_ID, checkpoint_id
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@care_episode_router.get("/patients/{patient_id}")
async def care_episodes_for_patient(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return {"patient_id": patient_id, "episodes": get_care_episode_service().list_for_patient(patient_id)}


@care_episode_router.get("/{episode_id}/timeline")
async def care_episode_timeline(
    episode_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    try:
        return get_care_episode_service().timeline(episode_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@care_episode_router.post("/demo06/acceptance")
async def care_episode_demo06_acceptance(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return _demo().run_acceptance_sequence()


@care_episode_router.post("/links/{link_id}/reverse")
async def reverse_episode_link(
    link_id: str,
    body: ReverseLinkRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    from src.medical.case.service import get_medx_case_store
    from src.medical.synthetic_case.constants import DEMO06_CASE_ID

    events = get_medx_case_store().fetch_events_as_of_current(DEMO06_CASE_ID)
    txn = events[-1].txn_serial if events else None
    return get_care_episode_service().reverse_link(
        link_id,
        actor_id=principal.actor_id,
        rationale=body.rationale,
        case_txn_serial=txn,
    )


@care_episode_router.post("/links/{link_id}/confirm")
async def confirm_episode_link(
    link_id: str,
    body: ConfirmLinkRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del body
    return get_care_episode_service().confirm_association(link_id, actor_id=principal.actor_id)


@care_episode_router.get("/demo06/timeline/revoked-access")
async def care_episode_timeline_revoked_radiology(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Demonstrate read-time redaction — timeline shape preserved, radiology milestones hidden."""
    del principal
    denied: Set[str] = {"src-radiology", "radiology"}
    return get_care_episode_service().timeline(
        DEMO06_IMAGING_EPISODE_ID, denied_sources=denied
    )
# MX-03 convention export
router = care_episode_router
