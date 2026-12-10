"""Site policy release errors — fail closed on approval and activation."""

from __future__ import annotations


class SitePolicyError(Exception):
    """Base error for site policy release operations."""


class SitePolicyValidationError(SitePolicyError):
    """Draft content failed an existing policy validator."""


class SitePolicyAuthorizationError(SitePolicyError):
    """Operator lacks medx:policy_admin for the requested site scope."""


class SitePolicyStateError(SitePolicyError):
    """Illegal transition for draft or activation state."""


class SitePolicyConflictError(SitePolicyError):
    """Conflicting active or pending release for the same site and capability."""


class SitePolicyDependencyError(SitePolicyError):
    """Activation blocked until companion capability versions align."""


class SitePolicyReplayGuardError(SitePolicyError):
    """Historical replay must not observe live site policy mutations."""