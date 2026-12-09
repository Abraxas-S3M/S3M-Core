"""Cohort workflow errors — fail closed on policy, authz, or definition violations."""

from __future__ import annotations


class MedxCohortError(Exception):
    """Base cohort error."""


class MedxCohortForbiddenError(MedxCohortError):
    """Research identity lacks permission for the requested cohort operation."""


class MedxCohortValidationError(MedxCohortError):
    """Definition or query failed structural or policy validation."""


class MedxCohortStateError(MedxCohortError):
    """Illegal approval transition or run against non-approved definition."""


class MedxCohortProfileError(MedxCohortError):
    """Site data profile incompatible with definition requirements."""