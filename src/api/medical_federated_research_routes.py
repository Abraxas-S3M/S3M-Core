"""MEDX federated research demo API — synthetic two-site rehearsal only."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.medical.federated_research.coordinator import FederatedResearchCoordinator
from src.medical.federated_research.coordinator_store import FederatedCoordinatorStore
from src.medical.federated_research.site_executor import FederatedSiteExecutor
from src.medical.federated_research.site_store import FederatedSiteStore
from src.medical.federated_research.synthetic_data import seed_site_alpha, seed_site_bravo
from src.medical.flags import medx_api_enabled

research_router = APIRouter(prefix="/research/federated", tags=["MEDX Federated Research"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


def _data_root() -> Path:
    return Path((os.environ.get("S3M_MEDX_FEDERATED_DATA") or "data/federated_research_demo").strip())


@lru_cache(maxsize=1)
def _demo_stack() -> Dict[str, Any]:
    root = _data_root()
    alpha_store = FederatedSiteStore(root / "site-alpha.db")
    bravo_store = FederatedSiteStore(root / "site-bravo.db")
    seed_site_alpha(alpha_store)
    seed_site_bravo(bravo_store, variant="full")
    coord_store = FederatedCoordinatorStore(root / "coordinator.db")
    return {
        "alpha_store": alpha_store,
        "bravo_store": bravo_store,
        "alpha_exec": FederatedSiteExecutor(alpha_store),
        "bravo_exec": FederatedSiteExecutor(bravo_store),
        "coordinator": FederatedResearchCoordinator(coord_store),
        "coord_store": coord_store,
    }


class StartRunBody(BaseModel):
    cohort_id: str
    cohort_revision: str
    template_id: str
    dimensions: Dict[str, str]
    bounded_parameters: Dict[str, Any] = Field(default_factory=dict)
    run_id: Optional[str] = None


class DispatchBody(BaseModel):
    grant_id: str
    tenant_id: str
    actor_id: str
    force_redispatch: bool = False


@research_router.post("/demo/reset")
async def reset_demo() -> Dict[str, str]:
    _ensure_api_enabled()
    _demo_stack.cache_clear()
    _demo_stack()
    return {"status": "reset", "data_root": str(_data_root())}


@research_router.post("/runs")
async def start_run(body: StartRunBody) -> Dict[str, Any]:
    _ensure_api_enabled()
    coord: FederatedResearchCoordinator = _demo_stack()["coordinator"]
    try:
        run_id = coord.start_run(
            cohort_id=body.cohort_id,
            cohort_revision=body.cohort_revision,
            template_id=body.template_id,
            dimensions=body.dimensions,
            bounded_parameters=body.bounded_parameters,
            run_id=body.run_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"run_id": run_id}


@research_router.post("/runs/{run_id}/sites/{site_id}/dispatch")
async def dispatch_site(run_id: str, site_id: str, body: DispatchBody) -> Dict[str, Any]:
    _ensure_api_enabled()
    stack = _demo_stack()
    coord: FederatedResearchCoordinator = stack["coordinator"]
    exec_map = {"site-alpha": stack["alpha_exec"], "site-bravo": stack["bravo_exec"]}
    if site_id not in exec_map:
        raise HTTPException(status_code=404, detail="unknown demo site")
    executor: FederatedSiteExecutor = exec_map[site_id]

    def _execute(**kwargs: Any) -> Dict[str, Any]:
        return executor.execute(**kwargs)

    try:
        return coord.dispatch_site(
            run_id=run_id,
            site_id=site_id,
            grant_id=body.grant_id,
            tenant_id=body.tenant_id,
            actor_id=body.actor_id,
            execute_fn=_execute,
            force_redispatch=body.force_redispatch,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@research_router.get("/runs/{run_id}/summary")
async def run_summary(run_id: str) -> Dict[str, Any]:
    _ensure_api_enabled()
    coord: FederatedResearchCoordinator = _demo_stack()["coordinator"]
    try:
        return coord.summarize_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@research_router.get("/runs/{run_id}/audit")
async def run_audit(run_id: str) -> Dict[str, Any]:
    _ensure_api_enabled()
    coord: FederatedResearchCoordinator = _demo_stack()["coordinator"]
    return coord.persisted_data_audit(run_id)
# MX-03 convention export
router = research_router
