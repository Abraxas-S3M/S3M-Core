"""Double-submit CSRF for MEDX browser session cookies (MX-53)."""

from __future__ import annotations

import hmac
import secrets
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from src.medical.identity.config import IdentityPolicy, load_identity_policy

CSRF_COOKIE_NAME = "medx_csrf"
_CSRF_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def attach_csrf_cookie(response: Response, policy: Optional[IdentityPolicy] = None) -> str:
    pol = policy or load_identity_policy()
    token = new_csrf_token()
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        httponly=False,
        secure=pol.secure_cookie,
        samesite=pol.same_site,
        max_age=pol.absolute_timeout_hours * 3600,
    )
    return token


def clear_csrf_cookie(response: Response, policy: Optional[IdentityPolicy] = None) -> None:
    pol = policy or load_identity_policy()
    response.delete_cookie(CSRF_COOKIE_NAME, samesite=pol.same_site)


def _session_cookie_present(request: Request) -> bool:
    policy = load_identity_policy()
    return bool(request.cookies.get(policy.cookie_name, "").strip())


def _bearer_present(request: Request) -> bool:
    auth = request.headers.get("Authorization", "")
    return auth.startswith("Bearer ")


def _fixture_headers_present(request: Request) -> bool:
    from src.medical.identity.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER

    return bool(request.headers.get(FIXTURE_ACTOR_HEADER) or request.headers.get(FIXTURE_TOKEN_HEADER))


def _scim_path(request: Request) -> bool:
    return "/scim/" in request.url.path


def csrf_required_for_request(request: Request) -> bool:
    if request.method.upper() in _CSRF_SAFE_METHODS:
        return False
    if not _session_cookie_present(request):
        return False
    if _bearer_present(request):
        return False
    if _fixture_headers_present(request):
        return False
    if _scim_path(request):
        return False
    return True


def enforce_csrf_header(request: Request) -> None:
    if not csrf_required_for_request(request):
        return
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME, "")
    header_token = request.headers.get("X-CSRF-Token", "")
    if not cookie_token or not header_token:
        raise HTTPException(status_code=403, detail="csrf_failed")
    if not hmac.compare_digest(cookie_token, header_token):
        raise HTTPException(status_code=403, detail="csrf_failed")


class MedxCsrfMiddleware(BaseHTTPMiddleware):
    """Reject unsafe cookie-session API calls without a matching CSRF double-submit token."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if csrf_required_for_request(request):
            try:
                enforce_csrf_header(request)
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return await call_next(request)
