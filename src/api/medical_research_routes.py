"""MEDX research workspace API — synthetic aggregate study runs only."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.pet.errors import MedxPetForbiddenError
from src.medical.pet.principal import MedxPrincipal
from src.medical.research.authz import ResearchAuthorizationError
from src.medical.research.fixtures import seed_research_demo
from src.medical.research.service import get_medx_research_service
from src.medical.research.workspace_view import (
    render_manifest_reproduce_page,
    render_workspace_compare_page,
)

research_router = APIRouter(prefix="/research", tags=["MEDX Research Workspace"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


def _principal(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
    role: Optional[str] = None,
) -> MedxPrincipal:
    try:
        return MedxPrincipal.from_headers(
            tenant_id=tenant_id,
            actor_id=actor_id,
            patient_scope=patient_scope,
            role=role or "researcher",
        )
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


def _auth_error(exc: ResearchAuthorizationError) -> HTTPException:
    return HTTPException(status_code=403, detail=str(exc))


class BeginRunBody(BaseModel):
    study_approval_id: str
    site_versions: Optional[Dict[str, str]] = None
    parameters: Optional[Dict[str, Any]] = None
    analysis_code_version: Optional[str] = None
    policy_version: Optional[str] = None


class ExecuteRunBody(BaseModel):
    simulate_interrupt_before_finalize: bool = False
    resume_token: Optional[str] = None


@research_router.get("/status")
async def research_status() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_medx_research_service().status()


@research_router.post("/demo/seed")
async def research_seed_demo(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id or "tenant-medx-research-demo", actor_id=actor_id or "researcher-demo")
    svc = get_medx_research_service()
    meta = seed_research_demo(svc.repository, tenant_id=principal.tenant_id)
    return {"seeded": True, "meta": meta, "synthetic_non_identifying": True}


@research_router.post("/runs")
async def begin_research_run(
    body: BeginRunBody,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        return svc.begin_run(
            principal,
            study_approval_id=body.study_approval_id,
            site_versions=body.site_versions,
            parameters=body.parameters,
            analysis_code_version=body.analysis_code_version,
            policy_version=body.policy_version,
        )
    except ResearchAuthorizationError as exc:
        raise _auth_error(exc) from exc


@research_router.post("/runs/{run_id}/execute")
async def execute_research_run(
    run_id: str,
    body: ExecuteRunBody,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        return svc.execute_run(
            principal,
            run_id=run_id,
            simulate_interrupt_before_finalize=body.simulate_interrupt_before_finalize,
            resume_token=body.resume_token,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc


@research_router.post("/runs/{run_id}/review")
async def review_research_run(
    run_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        return svc.review_run(principal, run_id=run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@research_router.get("/runs/{run_id}")
async def get_research_run(
    run_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    rec = get_medx_research_service().repository.get_run(run_id)
    if rec is None or rec.tenant_id != principal.tenant_id:
        raise HTTPException(status_code=404, detail="run not found")
    return {"run": rec.to_dict()}


@research_router.get("/runs/compare")
async def compare_research_runs(
    left_run_id: str = Query(...),
    right_run_id: str = Query(...),
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        return svc.compare_runs(principal, left_run_id=left_run_id, right_run_id=right_run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    except ResearchAuthorizationError as exc:
        raise _auth_error(exc) from exc


@research_router.get("/workspace/compare", response_class=HTMLResponse)
async def workspace_compare_html(
    left_run_id: str = Query(...),
    right_run_id: str = Query(...),
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> str:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        comparison = svc.compare_runs(principal, left_run_id=left_run_id, right_run_id=right_run_id)
    except (KeyError, ResearchAuthorizationError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return render_workspace_compare_page(
        left=comparison["left"],
        right=comparison["right"],
        comparison={k: v for k, v in comparison.items() if k not in ("left", "right")},
    )


@research_router.get("/runs/{run_id}/reproduce")
async def reproduce_research_run(
    run_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        return svc.reproduce_run(principal, run_id=run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc


@research_router.get("/runs/{run_id}/reproduce/view", response_class=HTMLResponse)
async def reproduce_research_run_html(
    run_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> str:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        result = svc.reproduce_run(principal, run_id=run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    return render_manifest_reproduce_page(result)


@research_router.get("/runs/{run_id}/export")
async def export_research_run(
    run_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    svc = get_medx_research_service()
    try:
        return svc.export_run(principal, run_id=run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="run not found") from exc
    except ResearchAuthorizationError as exc:
        raise _auth_error(exc) from exc
# MX-03 convention export
router = research_router
