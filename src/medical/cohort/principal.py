"""Research principal — study purpose and aggregate permissions separate from patient-care scope."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import FrozenSet, Optional


class ResearchDataPermission(StrEnum):
    """What a research actor may see; never elevates to full patient-care chart access."""

    DEFINE_DRAFT = "research:define_draft"
    REVIEW_DEFINITION = "research:review_definition"
    EXECUTE_APPROVED = "research:execute_approved"
    TRIAL_INSPECT = "research:trial_inspect_aggregates"


@dataclass(frozen=True)
class MedxResearchPrincipal:
    """Caller for cohort definition and execution — bound to study identity, not care routing."""

    tenant_id: str
    actor_id: str
    study_identity_id: str
    declared_study_purpose: str
    permissions: FrozenSet[ResearchDataPermission]
    role: str = "researcher"

    def has_permission(self, permission: ResearchDataPermission) -> bool:
        return permission in self.permissions

    def require_permission(self, permission: ResearchDataPermission) -> None:
        from src.medical.cohort.errors import MedxCohortForbiddenError

        if not self.has_permission(permission):
            raise MedxCohortForbiddenError(
                f"actor {self.actor_id!r} lacks {permission.value} for study {self.study_identity_id!r}"
            )

    @classmethod
    def researcher_draft(
        cls,
        *,
        tenant_id: str = "tenant-research-demo",
        actor_id: str = "researcher-alpha",
        study_identity_id: str = "study-t2d-outcomes",
        study_purpose: str = "Type 2 diabetes outcomes surveillance (synthetic)",
    ) -> MedxResearchPrincipal:
        return cls(
            tenant_id=tenant_id,
            actor_id=actor_id,
            study_identity_id=study_identity_id,
            declared_study_purpose=study_purpose,
            permissions=frozenset(
                {
                    ResearchDataPermission.DEFINE_DRAFT,
                    ResearchDataPermission.TRIAL_INSPECT,
                }
            ),
        )

    @classmethod
    def reviewer(
        cls,
        *,
        tenant_id: str = "tenant-research-demo",
        actor_id: str = "irb-reviewer",
        study_identity_id: str = "study-t2d-outcomes",
        study_purpose: str = "Type 2 diabetes outcomes surveillance (synthetic)",
    ) -> MedxResearchPrincipal:
        return cls(
            tenant_id=tenant_id,
            actor_id=actor_id,
            study_identity_id=study_identity_id,
            declared_study_purpose=study_purpose,
            permissions=frozenset(
                {
                    ResearchDataPermission.REVIEW_DEFINITION,
                    ResearchDataPermission.EXECUTE_APPROVED,
                    ResearchDataPermission.TRIAL_INSPECT,
                }
            ),
        )

    @classmethod
    def executor(
        cls,
        *,
        tenant_id: str = "tenant-research-demo",
        actor_id: str = "analyst-site-alpha",
        study_identity_id: str = "study-t2d-outcomes",
        study_purpose: str = "Type 2 diabetes outcomes surveillance (synthetic)",
    ) -> MedxResearchPrincipal:
        return cls(
            tenant_id=tenant_id,
            actor_id=actor_id,
            study_identity_id=study_identity_id,
            declared_study_purpose=study_purpose,
            permissions=frozenset(
                {
                    ResearchDataPermission.EXECUTE_APPROVED,
                    ResearchDataPermission.TRIAL_INSPECT,
                }
            ),
        )

    def purpose_matches(self, definition_purpose: str) -> bool:
        return (definition_purpose or "").strip() == (self.declared_study_purpose or "").strip()