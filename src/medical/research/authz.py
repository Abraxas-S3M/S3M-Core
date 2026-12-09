"""Research-purpose authorization — fails closed when approval missing or expired."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from src.medical.research.models import StudyPurpose


class ResearchAuthorizationError(PermissionError):
    """Caller lacks a valid study-purpose grant."""


@dataclass(frozen=True)
class ResearchPurposeGrant:
    """Approved research activity bound to one cohort version (Prompt 26)."""

    approval_id: str
    tenant_id: str
    study_purpose: StudyPurpose
    cohort_approval_id: str
    approved_cohort_version: str
    policy_version: str
    expires_at: str
    approved_by: str
    export_allowed: bool = True

    def is_expired(self, *, now: Optional[datetime] = None) -> bool:
        instant = now or datetime.now(timezone.utc)
        exp = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return instant >= exp

    def require_active(self) -> None:
        if self.is_expired():
            raise ResearchAuthorizationError(f"study approval {self.approval_id!r} expired")


def assert_research_role(role: str) -> None:
    normalized = (role or "").strip().lower()
    if normalized not in ("researcher", "auditor", "medx_demo"):
        raise ResearchAuthorizationError(
            f"role {normalized!r} cannot initiate or review research workspace runs"
        )