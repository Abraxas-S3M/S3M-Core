"""MFA evidence enforcement for clinician and admin capabilities."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from src.medical.identity.config import IdentityPolicy, load_identity_policy
from src.medical.platform_hooks import append_audit
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _amr_values(claims: Mapping[str, Any]) -> set[str]:
    raw = claims.get("amr")
    if isinstance(raw, str):
        return {raw.strip().lower()}
    if isinstance(raw, (list, tuple)):
        return {str(v).strip().lower() for v in raw if str(v).strip()}
    return set()


def _acr_value(claims: Mapping[str, Any]) -> str:
    for key in ("acr", "authnContextClassRef"):
        raw = claims.get(key)
        if raw is not None and str(raw).strip():
            return str(raw).strip()
    return ""


def mfa_satisfied_from_claims(
    claims: Mapping[str, Any],
    *,
    policy: Optional[IdentityPolicy] = None,
    cert_auth: bool = False,
) -> bool:
    if cert_auth:
        return True
    pol = policy or load_identity_policy()
    amr = _amr_values(claims)
    if amr & pol.mfa_accepted_amr:
        return True
    acr = _acr_value(claims)
    if acr and acr in pol.mfa_min_acr_values:
        return True
    return False


def capability_requires_mfa(cap: MedxCapability, policy: IdentityPolicy) -> bool:
    return cap in policy.mfa_required_capabilities


def enforce_mfa_for_principal(
    principal: MedxWorkflowPrincipal,
    claims: Mapping[str, Any],
    *,
    auth_source: str,
    cert_auth: bool = False,
    policy: Optional[IdentityPolicy] = None,
) -> None:
    """Raise HTTPException-compatible denial via caller when MFA missing for privileged caps."""
    if auth_source in {"gui_jwt_scope", "medx_fixture_demo", "test"}:
        return
    pol = policy or load_identity_policy()
    needs = [c for c in principal.capabilities if capability_requires_mfa(c, pol)]
    if not needs:
        return
    if mfa_satisfied_from_claims(claims, policy=pol, cert_auth=cert_auth):
        return
    append_audit(
        "identity",
        "mfa_required_denied",
        {
            "actor_id": principal.actor_id,
            "tenant_id": principal.tenant_id,
            "auth_source": auth_source,
            "capabilities": [c.value for c in needs],
        },
    )
    from fastapi import HTTPException

    raise HTTPException(status_code=403, detail="MEDX MFA evidence required for privileged access")
