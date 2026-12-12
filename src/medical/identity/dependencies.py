"""Unified MEDX principal dependency — SSO sessions, CAC/PIV, JWT, demo fixtures."""

from __future__ import annotations

import os
from typing import Callable, Optional

from fastapi import Depends, HTTPException, Request

from src.api.gui_bridge.auth_routes import _verify_token
from src.medical.flags import medx_workflow_enabled
from src.medical.identity.break_glass import get_break_glass_service
from src.medical.identity.config import load_identity_policy
from src.medical.identity.mfa import enforce_mfa_for_principal
from src.medical.identity.role_mapping import principal_from_claims
from src.medical.identity.session import resolve_session_principal
from src.medical.identity.store import get_identity_store
from src.medical.identity.x509 import principal_from_client_certificate
from src.medical.workflow.fixture_registry import resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.scope import resolve_jwt_principal

FIXTURE_ACTOR_HEADER = "X-Medx-Fixture-Actor"
FIXTURE_TOKEN_HEADER = "X-Medx-Fixture-Token"


def medx_fixture_auth_allowed(request: Optional[Request] = None) -> bool:
    """Isolated demo app sets ``app.state.medx_fixture_auth``; production must reject fixture headers."""
    if request is not None:
        if getattr(getattr(request, "app", None), "state", None) is not None:
            if getattr(request.app.state, "medx_fixture_auth", False):
                return True
    return os.environ.get("S3M_MEDX_FIXTURE_AUTH", "").strip().lower() in {"1", "true", "yes"}


def _ensure_workflow_enabled() -> None:
    if not medx_workflow_enabled():
        raise HTTPException(status_code=503, detail="MEDX workflow disabled by S3M_MEDX_WORKFLOW_ENABLED")


def _reject_fixture_headers_on_production(request: Request) -> None:
    if medx_fixture_auth_allowed(request):
        return
    if request.headers.get(FIXTURE_ACTOR_HEADER) or request.headers.get(FIXTURE_TOKEN_HEADER):
        from src.medical.platform_hooks import append_audit

        append_audit(
            "identity",
            "fixture_header_rejected",
            {"path": request.url.path, "severity": "medium"},
        )
        raise HTTPException(status_code=403, detail="MEDX fixture authentication not permitted on this app")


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
    return resolve_jwt_principal(sub)


def _principal_from_cookie_session(
    request: Request,
) -> Optional[tuple[MedxWorkflowPrincipal, dict, str]]:
    policy = load_identity_policy()
    cookie = request.cookies.get(policy.cookie_name, "")
    resolved = resolve_session_principal(cookie)
    if resolved is None:
        return None
    session, claims = resolved
    principal = principal_from_claims(claims, auth_source=session.auth_source)
    if principal is None:
        get_identity_store().delete_session(session.session_id)
        return None
    principal = MedxWorkflowPrincipal(
        actor_id=principal.actor_id,
        tenant_id=principal.tenant_id,
        capabilities=principal.capabilities,
        patient_grants=principal.patient_grants,
        source_grants=principal.source_grants,
        auth_source=session.auth_source,
        access_grant_ids=principal.access_grant_ids,
    )
    if session.mfa_satisfied and "amr" not in claims:
        claims = dict(claims)
        claims["amr"] = ["mfa"]
    return principal, claims, session.auth_source


async def get_medx_principal(
    request: Request,
    *,
    allow_fixture: bool = False,
) -> MedxWorkflowPrincipal:
    _reject_fixture_headers_on_production(request)

    policy = load_identity_policy()
    client_ip = (request.client.host if request.client else "") or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()

    cert_header = request.headers.get(policy.client_cert_header, "")
    if cert_header:
        cert_principal = principal_from_client_certificate(
            cert_header,
            client_ip=client_ip,
            policy=policy,
        )
        if cert_principal is not None:
            principal = get_break_glass_service().apply_active_grants(cert_principal)
            enforce_mfa_for_principal(
                principal,
                {"amr": "hwk"},
                auth_source="x509_cac_piv",
                cert_auth=True,
                policy=policy,
            )
            get_identity_store().record_user_activity(cert_principal.actor_id)
            return principal

    session_hit = _principal_from_cookie_session(request)
    if session_hit is not None:
        principal, claims, auth_source = session_hit
        principal = get_break_glass_service().apply_active_grants(principal)
        enforce_mfa_for_principal(
            principal,
            claims,
            auth_source=auth_source,
            cert_auth=auth_source == "x509_cac_piv",
            policy=policy,
        )
        get_identity_store().record_user_activity(principal.actor_id)
        return principal

    principal = _principal_from_bearer(request)
    if principal is not None:
        principal = get_break_glass_service().apply_active_grants(principal)
        enforce_mfa_for_principal(principal, {}, auth_source=principal.auth_source, policy=policy)
        return principal

    if allow_fixture or medx_fixture_auth_allowed(request):
        actor = request.headers.get(FIXTURE_ACTOR_HEADER, "")
        token = request.headers.get(FIXTURE_TOKEN_HEADER, "")
        fixture = resolve_fixture_principal(actor, token)
        if fixture is not None:
            return get_break_glass_service().apply_active_grants(fixture)

    raise HTTPException(status_code=401, detail="MEDX requires authenticated principal")


async def get_medx_principal_strict(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    return await get_medx_principal(request, allow_fixture=False)


async def get_medx_principal_with_fixture(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    return await get_medx_principal(request, allow_fixture=True)


async def get_medx_principal_or_fixture(
    request: Request,
    _: None = Depends(_ensure_workflow_enabled),
) -> MedxWorkflowPrincipal:
    return await get_medx_principal_with_fixture(request)


def override_medx_principal(principal: MedxWorkflowPrincipal) -> Callable[..., MedxWorkflowPrincipal]:
    async def _dep() -> MedxWorkflowPrincipal:
        return principal

    return _dep
