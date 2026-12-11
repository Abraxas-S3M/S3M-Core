"""HTTP API for MEDX site policy release operator workflow (synthetic pilots)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.site_policy.errors import (
    SitePolicyAuthorizationError,
    SitePolicyConflictError,
    SitePolicyDependencyError,
    SitePolicyReplayGuardError,
    SitePolicyStateError,
    SitePolicyValidationError,
)
from src.medical.site_policy.service import SitePolicyReleaseService, get_site_policy_release_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

site_policy_router = APIRouter(prefix="/site-policy", tags=["MEDX Site Policy Release"])


def _ensure_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


def _svc() -> SitePolicyReleaseService:
    return get_site_policy_release_service()


def _map_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, SitePolicyAuthorizationError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, (SitePolicyValidationError, SitePolicyDependencyError)):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, SitePolicyConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, SitePolicyReplayGuardError):
        return HTTPException(status_code=412, detail=str(exc))
    if isinstance(exc, SitePolicyStateError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


class DraftCreateRequest(BaseModel):
    site_ids: List[str] = Field(min_length=1)
    capability: str
    proposed_content: Dict[str, Any]
    migration_rule: Optional[str] = None
    scheduled_activation_at: Optional[str] = None


class DraftActionRequest(BaseModel):
    draft_id: str


class ActivateRequest(BaseModel):
    reconcile: bool = False


class ReplayCheckpointRequest(BaseModel):
    checkpoint_id: str
    site_id: str


@site_policy_router.get("/release-reference")
async def get_release_reference(
    site_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    del principal
    return _svc().release_reference_summary(site_id)


@site_policy_router.post("/drafts")
async def create_policy_draft(
    body: DraftCreateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().create_draft(
            principal=principal,
            site_ids=body.site_ids,
            capability=body.capability,
            proposed_content=body.proposed_content,
            migration_rule=body.migration_rule,
            scheduled_activation_at=body.scheduled_activation_at,
        )
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/drafts/{draft_id}/submit")
async def submit_draft(
    draft_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().submit_for_approval(draft_id, principal=principal)
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/drafts/{draft_id}/approve")
async def approve_draft(
    draft_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().approve_draft(draft_id, principal=principal)
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/drafts/{draft_id}/preview")
async def preview_draft(
    draft_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().preview_draft(draft_id, principal=principal)
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/drafts/{draft_id}/activate")
async def activate_draft(
    draft_id: str,
    body: ActivateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().activate_draft(
            draft_id,
            principal=principal,
            reconcile=body.reconcile,
        )
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/sites/{site_id}/pause")
async def pause_site_policy(
    site_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().pause_site(site_id, principal=principal)
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/sites/{site_id}/unpause")
async def unpause_site_policy(
    site_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().unpause_site(site_id, principal=principal)
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/sites/{site_id}/rollback")
async def rollback_site_policy(
    site_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    try:
        return _svc().rollback_site(site_id, principal=principal)
    except Exception as exc:
        raise _map_errors(exc) from exc


@site_policy_router.post("/replay-checkpoints")
async def register_replay_checkpoint(
    body: ReplayCheckpointRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    del principal
    return _svc().register_replay_checkpoint(body.checkpoint_id, site_id=body.site_id)


@site_policy_router.get("/replay-checkpoints/{checkpoint_id}/guard")
async def replay_guard(
    checkpoint_id: str,
    site_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    del principal
    try:
        return _svc().verify_replay_guard(checkpoint_id, site_id)
    except Exception as exc:
        raise _map_errors(exc) from exc
# MX-03 convention export
router = site_policy_router
