"""HTTP surface for MEDX synthetic pilot rehearsal (Prompts 21–29)."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends

from src.medical.pilot.rehearsal import get_pilot_rehearsal
from src.medical.pilot.scorecard import ReadinessScorecardBuilder
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

pilot_router = APIRouter(prefix="/pilot", tags=["MEDX Pilot Rehearsal"])


@pilot_router.post("/reset")
async def pilot_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().reset_all_stores()


@pilot_router.post("/seed")
async def pilot_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().seed_companion_genetics_research()


@pilot_router.post("/run")
async def pilot_run_full(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    body = get_pilot_rehearsal().run_full_rehearsal(write_scorecard=False)
    builder = ReadinessScorecardBuilder(layout=get_pilot_rehearsal().layout)
    body["readiness_scorecard"] = builder.build_from_rehearsal(body, run_pytest=False)
    return body


@pilot_router.get("/tracks/clinician")
async def pilot_track_clinician(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().run_clinician_track()


@pilot_router.get("/tracks/patient")
async def pilot_track_patient(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().run_patient_track()


@pilot_router.get("/tracks/research")
async def pilot_track_research(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().run_research_track()


@pilot_router.get("/tracks/genetics")
async def pilot_track_genetics(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().run_genetics_track()


@pilot_router.get("/resilience")
async def pilot_resilience(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    return get_pilot_rehearsal().run_resilience()


@pilot_router.get("/scorecard")
async def pilot_scorecard(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    del principal
    rehearsal = get_pilot_rehearsal().load_checkpoint()
    return ReadinessScorecardBuilder(layout=get_pilot_rehearsal().layout).build_from_rehearsal(
        rehearsal or {},
        run_pytest=False,
    )
# MX-03 convention export
router = pilot_router
