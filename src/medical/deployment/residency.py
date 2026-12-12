"""Data residency guard — profile outbound policy before knowledge and model gateway egress."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator, Optional

from src.medical.deployment.profile import DeploymentProfile, get_deployment_profile
from src.medical.platform_hooks import append_audit

_transfer_basis_ctx: ContextVar[Optional[str]] = ContextVar("medx_egress_transfer_basis", default=None)
_basis_lock = threading.Lock()


class ResidencyDeniedError(RuntimeError):
    """Outbound host blocked by deployment profile or missing cross-border transfer basis."""


def set_egress_transfer_basis(basis: Optional[str]) -> None:
    """Record operator-approved transfer mechanism for the current egress context."""
    _transfer_basis_ctx.set((basis or "").strip() or None)


@contextmanager
def egress_transfer_basis(basis: str) -> Iterator[None]:
    """Scoped cross-border transfer basis (e.g. GDPR SCC reference) for outbound calls."""
    token = _transfer_basis_ctx.set(basis.strip())
    try:
        yield
    finally:
        _transfer_basis_ctx.reset(token)


def assert_host_residency_allowed(
    host: str,
    *,
    category: str,
    transfer_basis: Optional[str] = None,
) -> None:
    """Enforce active deployment profile before any outbound HTTP (fail closed + audit)."""
    normalized = host.lower().strip()
    if not normalized:
        raise ResidencyDeniedError("invalid egress host")

    profile = get_deployment_profile()
    policy = profile.outbound_policy(category)

    if normalized not in policy.allowed_hosts:
        _audit_decision(
            profile,
            host=normalized,
            category=category,
            decision="deny_not_in_profile",
            transfer_basis=transfer_basis,
        )
        raise ResidencyDeniedError(
            f"egress host {normalized!r} not allowed for profile {profile.profile_id!r} "
            f"category {category!r}"
        )

    host_region = (policy.host_region(normalized) or profile.data_region).upper()
    site_region = profile.data_region.upper()
    basis = (transfer_basis or _transfer_basis_ctx.get() or "").strip()

    if host_region != site_region:
        if not basis or basis not in profile.approved_transfer_mechanisms:
            _audit_decision(
                profile,
                host=normalized,
                category=category,
                decision="deny_cross_border_no_basis",
                transfer_basis=basis or None,
                detail=f"host_region={host_region},site_region={site_region}",
            )
            raise ResidencyDeniedError(
                f"cross-border egress to {normalized!r} ({host_region}) requires an approved "
                f"transfer_basis for site region {site_region}"
            )
        _audit_decision(
            profile,
            host=normalized,
            category=category,
            decision="allow_cross_border",
            transfer_basis=basis,
            detail=f"host_region={host_region},site_region={site_region}",
        )
        return

    _audit_decision(
        profile,
        host=normalized,
        category=category,
        decision="allow_same_region",
        transfer_basis=None,
        detail=f"region={site_region}",
    )


def _audit_decision(
    profile: DeploymentProfile,
    *,
    host: str,
    category: str,
    decision: str,
    transfer_basis: Optional[str],
    detail: str = "",
) -> None:
    with _basis_lock:
        append_audit(
          "deployment",
          "residency_egress_decision",
            {
                "profile_id": profile.profile_id,
                "data_region": profile.data_region,
                "host": host,
                "category": category,
                "decision": decision,
                "transfer_basis": transfer_basis,
                "detail": detail,
            },
        )
