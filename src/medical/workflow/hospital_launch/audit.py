"""Redact launch secrets from audit-safe payloads — tokens must not appear in logs or UI audit trails."""

from __future__ import annotations

import re
from typing import Any, Dict

_REDACT_KEYS = frozenset(
    {
        "authorization_code",
        "code",
        "launch_token",
        "access_token",
        "refresh_token",
        "id_token",
        "password",
        "bearer",
    }
)

_TOKEN_PATTERN = re.compile(r"(?i)(launch|code|token|password|secret|bearer)[=_:\s]+[A-Za-z0-9._-]{8,}")


def redact_for_audit(payload: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in payload.items():
        lk = str(key).lower()
        if lk in _REDACT_KEYS or "token" in lk or "secret" in lk:
            out[key] = "[REDACTED]"
            continue
        if isinstance(value, dict):
            out[key] = redact_for_audit(value)
        elif isinstance(value, str) and _TOKEN_PATTERN.search(value):
            out[key] = "[REDACTED]"
        else:
            out[key] = value
    return out