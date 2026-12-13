"""Enterprise identity API — OIDC/SAML login, break-glass, access review, SCIM (MX-41)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from src.medical.identity.access_review import get_access_review_service
from src.medical.identity.break_glass import get_break_glass_service
from src.medical.identity.config import load_identity_policy
from src.medical.identity.dependencies import get_medx_principal_strict
from src.medical.identity.oidc import OidcRelyingParty
from src.medical.identity.saml import SamlServiceProvider
from src.medical.identity.scim import ScimError, ScimService, authorize_scim_request
from src.medical.platform_hooks import append_audit
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/identity", tags=["MEDX Enterprise Identity"])


@router.get("/session")
async def identity_session(request: Request) -> Dict[str, Any]:
    from src.medical.identity.session_api import session_from_cookie_request

    return session_from_cookie_request(request)


class BreakGlassRequest(BaseModel):
    patient_id: str = Field(min_length=1, max_length=256)
    reason: str = Field(min_length=8, max_length=2000)
    duration_minutes: Optional[int] = Field(default=None, ge=5, le=480)


def _session_cookie(response: Response, session_id: str) -> None:
    from src.medical.identity.csrf import attach_csrf_cookie

    policy = load_identity_policy()
    response.set_cookie(
        key=policy.cookie_name,
        value=session_id,
        httponly=True,
        secure=policy.secure_cookie,
        samesite=policy.same_site,
        max_age=policy.absolute_timeout_hours * 3600,
    )
    attach_csrf_cookie(response, policy)


@router.get("/oidc/login")
async def oidc_login(request: Request) -> RedirectResponse:
    policy = load_identity_policy()
    if not policy.oidc_enabled:
        raise HTTPException(status_code=404, detail="oidc_disabled")
    base = str(request.base_url).rstrip("/")
    start = OidcRelyingParty(public_base_url=base).start_login()
    return RedirectResponse(url=start.authorization_url, status_code=302)


@router.get("/oidc/callback")
async def oidc_callback(
    request: Request,
    response: Response,
    code: str = "",
    state: str = "",
) -> Dict[str, Any]:
    policy = load_identity_policy()
    if not policy.oidc_enabled:
        raise HTTPException(status_code=404, detail="oidc_disabled")
    if not code or not state:
        raise HTTPException(status_code=400, detail="oidc_missing_code")
    base = str(request.base_url).rstrip("/")
    try:
        principal, session_id = OidcRelyingParty(public_base_url=base).complete_login(code=code, state=state)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    _session_cookie(response, session_id)
    append_audit("identity", "oidc_login_complete", {"actor_id": principal.actor_id})
    return {"status": "ok", "actor_id": principal.actor_id, "auth_source": principal.auth_source}


@router.post("/saml/acs")
async def saml_acs(request: Request, response: Response, SAMLResponse: str = "") -> Dict[str, Any]:
    policy = load_identity_policy()
    if not policy.saml_enabled:
        raise HTTPException(status_code=404, detail="saml_disabled")
    if not SAMLResponse:
        raise HTTPException(status_code=400, detail="saml_missing_response")
    try:
        principal, session_id = SamlServiceProvider().complete_acs(SAMLResponse)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    _session_cookie(response, session_id)
    append_audit("identity", "saml_login_complete", {"actor_id": principal.actor_id})
    return {"status": "ok", "actor_id": principal.actor_id, "auth_source": principal.auth_source}


@router.post("/break-glass")
async def break_glass(
    body: BreakGlassRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_strict),
) -> Dict[str, Any]:
    updated = get_break_glass_service().activate(
        principal,
        patient_id=body.patient_id,
        reason=body.reason,
        duration_minutes=body.duration_minutes,
    )
    return {
        "status": "granted",
        "draft_notice": "DRAFT — clinician review required",
        "actor_id": updated.actor_id,
        "patient_grants": sorted(updated.patient_grants),
    }


@router.get("/access-review/grants")
async def access_review_grants(
    tenant_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_strict),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX policy_admin capability required")
    if principal.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="tenant scope denied")
    rows = get_access_review_service().tenant_active_grants_report(tenant_id)
    return {"tenant_id": tenant_id, "active_grants": rows}


@router.get("/access-review/inactive-accounts")
async def access_review_inactive(
    tenant_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_strict),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX policy_admin capability required")
    if principal.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="tenant scope denied")
    flagged = get_access_review_service().inactive_accounts(tenant_id=tenant_id)
    return {"tenant_id": tenant_id, "inactive_accounts": flagged}


@router.get("/access-review/break-glass-queue")
async def break_glass_queue(
    tenant_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_strict),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX policy_admin capability required")
    tid = tenant_id or principal.tenant_id
    if principal.tenant_id != tid:
        raise HTTPException(status_code=403, detail="tenant scope denied")
    items = get_access_review_service().break_glass_review_queue(tenant_id=tid)
    return {"tenant_id": tid, "items": items}


@router.get("/scim/v2/Users")
async def scim_list_users(
    request: Request,
    filter: Optional[str] = None,
) -> Dict[str, Any]:
    try:
        authorize_scim_request(request.headers.get("Authorization", ""))
        tenant = None
        if filter and "tenantId eq" in filter:
            tenant = filter.split('"')[1] if '"' in filter else None
        return ScimService().list_users(tenant_filter=tenant)
    except ScimError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.post("/scim/v2/Users")
async def scim_create_user(request: Request) -> Dict[str, Any]:
    try:
        authorize_scim_request(request.headers.get("Authorization", ""))
        body = await request.json()
        if not isinstance(body, dict):
            raise ScimError(400, "invalid_body")
        return ScimService().create_user(body)
    except ScimError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/scim/v2/Groups")
async def scim_list_groups(request: Request) -> Dict[str, Any]:
    try:
        authorize_scim_request(request.headers.get("Authorization", ""))
        return ScimService().list_groups()
    except ScimError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.post("/logout")
async def logout(request: Request, response: Response) -> Dict[str, str]:
    policy = load_identity_policy()
    session_id = request.cookies.get(policy.cookie_name, "")
    if session_id:
        from src.medical.identity.store import get_identity_store

        get_identity_store().delete_session(session_id)
    from src.medical.identity.csrf import CSRF_COOKIE_NAME, clear_csrf_cookie

    response.delete_cookie(policy.cookie_name)
    response.delete_cookie(CSRF_COOKIE_NAME)
    clear_csrf_cookie(response, policy)
    return {"status": "logged_out"}
