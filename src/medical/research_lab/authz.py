"""Authorization — molecular lab is researcher-only; never workflow care capabilities."""

from __future__ import annotations

from src.medical.pet.principal import MedxPrincipal

_ALLOWED_ROLES = frozenset({"researcher", "auditor", "medx_demo"})


class ResearchLabAuthorizationError(PermissionError):
    pass


def assert_research_lab_principal(principal: MedxPrincipal) -> None:
    role = str(principal.role or "").strip().lower()
    if role not in _ALLOWED_ROLES:
        raise ResearchLabAuthorizationError(
            f"role {role!r} cannot access molecular hypothesis lab (research plane only)"
        )


def require_research_lab_reader(principal: MedxPrincipal) -> None:
    """PET principal gate for API routes."""
    assert_research_lab_principal(principal)
