"""Grant records and authorization check surfaces for MEDX access lifecycle."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, FrozenSet, List, Optional, Sequence


class GrantKind(str, Enum):
    CLINICIAN_CARE = "clinician_care"
    PATIENT_CONTRIBUTION = "patient_contribution"
    GENOMIC_REVIEW = "genomic_review"
    RESEARCH_PURPOSE = "research_purpose"
    PATIENT_SHARING = "patient_sharing"


class GrantStatus(str, Enum):
    ACTIVE = "active"
    NARROWED = "narrowed"
    REVOKED = "revoked"
    EXPIRED = "expired"


class CheckSurface(str, Enum):
    PROJECTION = "projection"
    EXPORT_RELEASE = "export_release"
    SNAPSHOT_REUSE = "snapshot_reuse"
    CHECKPOINT_OPEN = "checkpoint_open"
    WORKER_RESUME = "worker_resume"
    NOTIFICATION_DELIVERY = "notification_delivery"
    AGGREGATE_VIEW = "aggregate_view"
    ADMIN_AUDIT_VIEW = "admin_audit_view"


@dataclass(frozen=True)
class MedxAccessGrantRevision:
    """One immutable revision of a grant — narrowing and revocation append new revisions."""

    grant_id: str
    revision: int
    grant_kind: GrantKind
    tenant_id: str
    site_id: str
    subject_actor_id: str
    patient_scope: FrozenSet[str]
    source_categories: FrozenSet[str]
    allowed_purpose: str
    permitted_actions: FrozenSet[str]
    issuer_actor_id: str
    effective_from: str
    effective_until: Optional[str]
    status: GrantStatus
    decision_basis: Dict[str, Any]
    recorded_at: str
    supersedes_revision: Optional[int] = None
    

    def is_effective_at(self, instant_iso: str) -> bool:
        if self.status in (GrantStatus.REVOKED, GrantStatus.EXPIRED):
            return False
        if instant_iso < self.effective_from:
            return False
        if self.effective_until and instant_iso >= self.effective_until:
            return False
        return True

    def allows_patient(self, patient_id: str) -> bool:
        pid = (patient_id or "").strip()
        if not pid:
            return False
        if "*" in self.patient_scope:
            return True
        if pid in self.patient_scope:
            return True
        for token in self.patient_scope:
            if token.endswith("*") and pid.startswith(token[:-1]):
                return True
        return False

    def allows_source_category(self, category: str) -> bool:
        cat = (category or "").strip()
        if not cat:
            return False
        if "*" in self.source_categories:
            return True
        return cat in self.source_categories

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "revision": self.revision,
            "grant_kind": self.grant_kind.value,
            "tenant_id": self.tenant_id,
            "site_id": self.site_id,
            "subject_actor_id": self.subject_actor_id,
            "patient_scope": sorted(self.patient_scope),
            "source_categories": sorted(self.source_categories),
            "allowed_purpose": self.allowed_purpose,
            "permitted_actions": sorted(self.permitted_actions),
            "issuer_actor_id": self.issuer_actor_id,
            "effective_from": self.effective_from,
            "effective_until": self.effective_until,
            "status": self.status.value,
            "decision_basis": _safe_basis_public(self.decision_basis),
            "recorded_at": self.recorded_at,
            "supersedes_revision": self.supersedes_revision,
        }


def _safe_basis_public(basis: Dict[str, Any]) -> Dict[str, Any]:
    """Audit reviewers see policy refs; omit restricted payload echoes."""
    out: Dict[str, Any] = {}
    for key, value in basis.items():
        if key in ("genomic_payload", "patient_body", "numerical_output"):
            out[key] = "[redacted]"
        elif isinstance(value, dict):
            out[key] = _safe_basis_public(value)
        else:
            out[key] = value
    return out


@dataclass(frozen=True)
class AccessCheckContext:
    surface: CheckSurface
    patient_id: Optional[str] = None
    source_id: Optional[str] = None
    source_category: Optional[str] = None
    purpose: Optional[str] = None
    action: Optional[str] = None
    grant_id: Optional[str] = None
    bound_grant_revision: Optional[int] = None
    checkpoint_id: Optional[str] = None
    snapshot_id: Optional[str] = None
    export_run_id: Optional[str] = None
    job_id: Optional[str] = None


@dataclass(frozen=True)
class AccessAuthorizationDecision:
    """Recorded authorization outcome — reused across projections, exports, and workers."""

    allowed: bool
    grant_id: Optional[str]
    grant_revision: Optional[int]
    surface: CheckSurface
    reason_codes: List[str] = field(default_factory=list)
    decision_basis: Dict[str, Any] = field(default_factory=dict)
    evaluated_at: str = ""
    actor_id: str = ""
    policy_version: str = ""

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "grant_id": self.grant_id,
            "grant_revision": self.grant_revision,
            "surface": self.surface.value,
            "reason_codes": list(self.reason_codes),
            "decision_basis": _safe_basis_public(self.decision_basis),
            "evaluated_at": self.evaluated_at,
            "actor_id": self.actor_id,
            "policy_version": self.policy_version,
        }

    def require_allowed(self) -> None:
        if not self.allowed:
            raise AccessAuthorizationError(
                ";".join(self.reason_codes) or "access_denied",
                decision=self,
            )


class AccessAuthorizationError(PermissionError):
    def __init__(self, message: str, *, decision: Optional[AccessAuthorizationDecision] = None) -> None:
        super().__init__(message)
        self.decision = decision


SOURCE_ID_TO_CATEGORY: Dict[str, str] = {
    "medplum": "clinical_documentation",
    "ohif": "imaging",
    "synthea": "clinical_documentation",
    "synthetic-curated-germline-panel": "genomics",
    "synthetic_genomics_lab_a": "genomics",
    "synthetic_genomics_lab_b": "genomics",
    "synthetic-reference-lab": "laboratory",
    "medx.patient_companion": "patient_companion",
    "monai": "imaging",
}


def source_category_for_id(source_id: str) -> str:
    sid = (source_id or "").strip()
    if sid in SOURCE_ID_TO_CATEGORY:
        return SOURCE_ID_TO_CATEGORY[sid]
    if "genom" in sid.lower():
        return "genomics"
    if "lab" in sid.lower():
        return "laboratory"
    return "clinical_documentation"


def merge_patient_scopes(scopes: Sequence[FrozenSet[str]]) -> FrozenSet[str]:
    merged: set[str] = set()
    for scope in scopes:
        merged.update(scope)
    return frozenset(merged)