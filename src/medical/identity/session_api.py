"""Session introspection for MEDX web clients — no secrets in responses (MX-53)."""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock
from typing import Any, Dict, List, Mapping

from fastapi import HTTPException, Request

from src.medical.identity.config import load_identity_policy
from src.medical.identity.mfa import mfa_satisfied_from_claims
from src.medical.identity.session import resolve_session_principal
from src.medical.identity.store import BreakGlassGrant, get_identity_store
from src.medical.workflow.principal import MedxWorkflowPrincipal

_SESSION_RATE_LOCK = Lock()
_SESSION_RATE_BUCKET: dict[str, list[float]] = defaultdict(list)
_SESSION_RATE_MAX_PER_MINUTE = 120


def _rate_limit_session_read(session_id: str) -> None:
    now = time.time()
    key = session_id[:16]
    with _SESSION_RATE_LOCK:
        window = [t for t in _SESSION_RATE_BUCKET[key] if now - t < 60.0]
        if len(window) >= _SESSION_RATE_MAX_PER_MINUTE:
            raise HTTPException(status_code=429, detail="session_rate_limited")
        window.append(now)
        _SESSION_RATE_BUCKET[key] = window


def _roles_from_claims(claims: Mapping[str, Any]) -> List[str]:
    raw = claims.get("groups") or claims.get("roles") or []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (list, tuple)):
        return [str(v) for v in raw if str(v).strip()]
    return []


def _display_name(claims: Mapping[str, Any], actor_id: str) -> str:
    for key in ("display_name", "name", "preferred_username", "upn", "email"):
        val = claims.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return actor_id


def _locale(claims: Mapping[str, Any]) -> str:
    for key in ("locale", "lang"):
        val = claims.get(key)
        if val is not None and str(val).strip():
            return str(val).strip().split("-")[0].lower()
    return "en"


def _mfa_block(session_mfa: bool, claims: Mapping[str, Any]) -> Dict[str, Any]:
    if session_mfa or mfa_satisfied_from_claims(claims):
        method = "mfa"
        if "hwk" in {str(a).lower() for a in (claims.get("amr") or []) if a}:
            method = "hwk"
        return {"satisfied": True, "method": method}
    return {"satisfied": False, "method": "none"}


def _public_break_glass(grants: List[BreakGlassGrant]) -> List[Dict[str, Any]]:
    return [
        {
            "grant_id": g.grant_id,
            "patient_id": g.patient_id,
            "reason": g.reason,
            "expires_at": g.expires_at,
            "review_status": g.review_status,
        }
        for g in grants
    ]


def build_session_payload(
    request: Request,
    principal: MedxWorkflowPrincipal,
    *,
    claims: Mapping[str, Any],
    idle_expires_at: str,
    absolute_expires_at: str,
    session_mfa: bool,
) -> Dict[str, Any]:
    policy = load_identity_policy()
    sid = request.cookies.get(policy.cookie_name, "")
    if sid:
        _rate_limit_session_read(sid)

    synthetic_fixture = principal.auth_source in {"fixture", "medx_fixture"} or bool(
        claims.get("synthetic_fixture")
    )
    user: Dict[str, Any] = {
        "id": principal.actor_id,
        "display_name": _display_name(claims, principal.actor_id),
        "roles": _roles_from_claims(claims),
        "capabilities": sorted(c.value for c in principal.capabilities),
        "tenant": principal.tenant_id,
        "locale": _locale(claims),
        "mfa": _mfa_block(session_mfa, claims),
    }
    if synthetic_fixture:
        user["synthetic_fixture"] = True

    grants = get_identity_store().active_break_glass_for_actor(principal.tenant_id, principal.actor_id)
    return {
        "user": user,
        "session": {
            "idle_expires_at": idle_expires_at,
            "absolute_expires_at": absolute_expires_at,
        },
        "break_glass": _public_break_glass(grants),
    }


def session_from_cookie_request(request: Request) -> Dict[str, Any]:
    policy = load_identity_policy()
    cookie = request.cookies.get(policy.cookie_name, "")
    if not cookie.strip():
        raise HTTPException(status_code=401, detail="no_session")
    resolved = resolve_session_principal(cookie)
    if resolved is None:
        raise HTTPException(status_code=401, detail="no_session")
    session, claims = resolved
    from src.medical.identity.role_mapping import principal_from_claims

    principal = principal_from_claims(claims, auth_source=session.auth_source)
    if principal is None:
        get_identity_store().delete_session(session.session_id)
        raise HTTPException(status_code=401, detail="no_session")
    principal = MedxWorkflowPrincipal(
        actor_id=principal.actor_id,
        tenant_id=principal.tenant_id,
        capabilities=principal.capabilities,
        patient_grants=principal.patient_grants,
        source_grants=principal.source_grants,
        auth_source=session.auth_source,
        access_grant_ids=principal.access_grant_ids,
    )
    return build_session_payload(
        request,
        principal,
        claims=claims,
        idle_expires_at=session.idle_expires_at,
        absolute_expires_at=session.absolute_expires_at,
        session_mfa=session.mfa_satisfied,
    )

