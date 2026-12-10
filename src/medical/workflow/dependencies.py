"""FastAPI dependencies for MEDX workflow — principals are always server-derived."""

from __future__ import annotations

from typing import Annotated, Callable, Optional

from fastapi import Depends, HTTPException, Request

from src.api.gui_bridge.auth_routes import _verify_token
from src.medical.flags import medx_workflow_enabled
from src.medical.workflow.fixture_registry import resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.scope import resolve_jwt_principal

FIXTURE_ACTOR_HEADER = "X-Medx-Fixture-Actor"
FIXTURE_TOKEN_HEADER = "X-Medx-Fixture-Token"


def _ensure_workflow_enabled() -> None:
    if not medx_workflow_enabled():
        raise HTTPException(status_code=503, detail="MEDX workflow disabled by S3M_MEDX_WORKFLOW_ENABLED")


def _principal_from_bearer(request: Request) -> Optional[MedxWorkflowPrincipal]:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return None
    payload = _verify_token(auth_header[7:])
    if payload is None:
        return None
    sub = str(payload.get("sub") or "").strip()
    if not sub:
        return None
    # JWT role claim is not used for MEDX grants; scope file defines tenant and capabilities.
    return resolve_jwt_principal(sub)


async def get_medx_workflow_principal(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    principal = _principal_from_bearer(request)
    if principal is None:
        raise HTTPException(status_code=401, detail="MEDX workflow requires authenticated principal")
    return principal


async def get_medx_workflow_principal_or_fixture(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    """Demo server entry: JWT when present, else synthetic fixture headers."""
    principal = _principal_from_bearer(request)
    if principal is not None:
        return principal
    actor = request.headers.get(FIXTURE_ACTOR_HEADER, "")
    token = request.headers.get(FIXTURE_TOKEN_HEADER, "")
    fixture = resolve_fixture_principal(actor, token)
    if fixture is not None:
        return fixture
    raise HTTPException(status_code=401, detail="MEDX workflow requires authenticated principal")


async def get_medx_workflow_fixture_principal(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    actor = request.headers.get(FIXTURE_ACTOR_HEADER, "")
    token = request.headers.get(FIXTURE_TOKEN_HEADER, "")
    principal = resolve_fixture_principal(actor, token)
    if principal is None:
        raise HTTPException(status_code=401, detail="Invalid MEDX workflow fixture credentials")
    return principal


def override_workflow_principal(principal: MedxWorkflowPrincipal) -> Callable[..., MedxWorkflowPrincipal]:
    """Test helper: return a FastAPI dependency override for JWT workflow routes."""

    async def _dep() -> MedxWorkflowPrincipal:
        return principal

    return _dep