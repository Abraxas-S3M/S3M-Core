"""FastAPI dependencies for MEDX workflow — principals are always server-derived."""

from __future__ import annotations

from typing import Callable

from fastapi import Depends, HTTPException, Request

from src.medical.flags import medx_workflow_enabled
from src.medical.identity.dependencies import (
    FIXTURE_ACTOR_HEADER,
    FIXTURE_TOKEN_HEADER,
    get_medx_principal,
    get_medx_principal_or_fixture,
    override_medx_principal,
)
from src.medical.workflow.fixture_registry import resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

# Re-export for existing imports across MEDX routes and tests.
__all__ = [
    "FIXTURE_ACTOR_HEADER",
    "FIXTURE_TOKEN_HEADER",
    "get_medx_workflow_principal",
    "get_medx_workflow_principal_or_fixture",
    "get_medx_workflow_fixture_principal",
    "override_workflow_principal",
]


def _ensure_workflow_enabled() -> None:
    if not medx_workflow_enabled():
        raise HTTPException(status_code=503, detail="MEDX workflow disabled by S3M_MEDX_WORKFLOW_ENABLED")


async def get_medx_workflow_principal(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    return await get_medx_principal(request, allow_fixture=False)


async def get_medx_workflow_principal_or_fixture(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    """Demo server entry: OIDC/SAML/x509/JWT when present, else synthetic fixture headers."""
    return await get_medx_principal_or_fixture(request)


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
    return override_medx_principal(principal)
