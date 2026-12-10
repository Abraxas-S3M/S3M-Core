"""Operational logging without restricted payloads — audit history uses decision store."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from src.medical.access_lifecycle.models import AccessAuthorizationDecision
from src.medical.access_lifecycle.policy import load_access_lifecycle_policy

_LOG = logging.getLogger("medx.access_lifecycle")


def log_authorization_decision(
    decision: AccessAuthorizationDecision,
    *,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    policy = load_access_lifecycle_policy()
    redact = set((policy.get("audit") or {}).get("operational_log_redact_fields") or [])
    safe_basis = {
        k: ("[redacted]" if k in redact else v) for k, v in (decision.decision_basis or {}).items()
    }
    payload = {
        "allowed": decision.allowed,
        "surface": decision.surface.value,
        "grant_id": decision.grant_id,
        "grant_revision": decision.grant_revision,
        "reason_codes": list(decision.reason_codes),
        "decision_basis": safe_basis,
        "policy_version": decision.policy_version,
    }
    if extra:
        payload.update({k: v for k, v in extra.items() if k not in redact})
    if decision.allowed:
        _LOG.info("medx_access_allowed", extra={"medx_access": payload})
    else:
        _LOG.warning("medx_access_denied", extra={"medx_access": payload})