"""MEDX synthetic imaging service-line operational scorecard routes."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse

from src.medical.imaging_operational.authz import OperationalScopeError
from src.medical.imaging_operational.constants import SERVICE_LINE_ID, SYNTHETIC_OPERATIONAL_LABEL
from src.medical.imaging_operational.dashboard import render_team_dashboard
from src.medical.imaging_operational.recorded_bundle import load_recorded_episodes_fixture
from src.medical.imaging_operational.service_factory import get_imaging_operational_scorecard_service
from src.medical.imaging_operational.simulation import run_coverage_simulation
from src.medical.imaging_operational.policy import load_operational_scorecard_policy
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

operational_router = APIRouter(prefix="/operational/imaging", tags=["MEDX Imaging Operational Scorecard"])


def _require_operational_read(principal: MedxWorkflowPrincipal) -> None:
    if not (
        principal.has_capability(MedxCapability.OPERATIONAL_METRICS)
        or principal.has_capability(MedxCapability.REVIEW)
    ):
        raise HTTPException(status_code=403, detail="operational scorecard read capability required")


@operational_router.post("/scorecard/compute")
async def compute_operational_scorecard(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    care_team_id: Optional[str] = Query(None),
    supersede_run_id: Optional[str] = Query(None),
) -> Dict[str, Any]:
    _require_operational_read(principal)
    svc = get_imaging_operational_scorecard_service()
    try:
        return svc.build_team_scorecard(
            principal, care_team_id=care_team_id, supersede_run_id=supersede_run_id
        )
    except OperationalScopeError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@operational_router.get("/scorecard/history")
async def scorecard_history(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_operational_read(principal)
    svc = get_imaging_operational_scorecard_service()
    return {
        "synthetic_label": SYNTHETIC_OPERATIONAL_LABEL,
        "service_line_id": SERVICE_LINE_ID,
        "runs": svc.list_scorecard_history(principal),
    }


@operational_router.get("/episodes/{episode_id}")
async def episode_detail(
    episode_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_operational_read(principal)
    svc = get_imaging_operational_scorecard_service()
    body = svc.episode_detail(principal, episode_id)
    if body is None:
        raise HTTPException(status_code=404, detail="episode not found or not authorized")
    return body


@operational_router.get("/dashboard", response_class=HTMLResponse)
async def operational_dashboard(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    include_simulation: bool = Query(True),
) -> HTMLResponse:
    _require_operational_read(principal)
    svc = get_imaging_operational_scorecard_service()
    scorecard = svc.build_team_scorecard(principal)
    history = svc.list_scorecard_history(principal)
    simulation = None
    if include_simulation:
        policy = load_operational_scorecard_policy()
        episodes = load_recorded_episodes_fixture()
        from src.medical.imaging_operational.authz import filter_episodes_for_principal

        scoped = filter_episodes_for_principal(episodes, principal)
        simulation = run_coverage_simulation(
            scoped, policy=policy, snapshot_at=scorecard["snapshot_at"]
        )
    html = render_team_dashboard(scorecard=scorecard, history=history, simulation=simulation)
    return HTMLResponse(content=html)


@operational_router.post("/simulation/coverage")
async def coverage_simulation(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_operational_read(principal)
    policy = load_operational_scorecard_policy()
    episodes = load_recorded_episodes_fixture()
    from src.medical.imaging_operational.authz import filter_episodes_for_principal

    scoped = filter_episodes_for_principal(episodes, principal)
    snap = scoped[0].snapshot_at if scoped else ""
    return run_coverage_simulation(scoped, policy=policy, snapshot_at=snap)
# MX-03 convention export
router = operational_router
