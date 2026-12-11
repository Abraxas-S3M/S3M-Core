"""SMART OAuth token exchange against recorded sandbox transport (no network in tests)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from fastapi import HTTPException

_REPO = Path(__file__).resolve().parents[3]
_RECORDED_TOKEN = _REPO / "fixtures" / "medical" / "smart" / "recorded_token_response_v1.json"

HttpTransport = Callable[[str, str, Mapping[str, str], Mapping[str, str]], Dict[str, Any]]


def recorded_sandbox_transport() -> HttpTransport:
    """Return fixture token response for SMART sandbox token URL."""

    def _transport(method: str, url: str, headers: Mapping[str, str], body: Mapping[str, str]) -> Dict[str, Any]:
        del method, url, headers, body
        return json.loads(_RECORDED_TOKEN.read_text(encoding="utf-8"))

    return _transport


def exchange_authorization_code(
    *,
    token_url: str,
    code: str,
    redirect_uri: str,
    client_id: str,
    code_verifier: str,
    transport: Optional[HttpTransport] = None,
) -> Dict[str, Any]:
    """Server-side authorization_code + PKCE exchange — tokens never returned to browser URL."""
    if transport is None:
        raise HTTPException(status_code=503, detail="smart_token_transport_not_configured")
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": code_verifier,
    }
    result = transport("POST", token_url, {"Content-Type": "application/x-www-form-urlencoded"}, form)
    if not isinstance(result, dict) or not result.get("access_token"):
        raise HTTPException(status_code=502, detail="smart_token_exchange_failed")
    return result
