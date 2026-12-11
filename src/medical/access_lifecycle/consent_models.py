"""Patient-controlled consent grants — category, purpose, recipient, and validity window."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, FrozenSet, Optional, Sequence


class ConsentDataCategory(str, Enum):
    CLINICAL = "clinical"
    LABS = "labs"
    IMAGING = "imaging"
    GENOMICS = "genomics"
    MENTAL_HEALTH = "mental_health"
    SUD_PART2 = "sud_part2"
    LIFESTYLE = "lifestyle"
    DEVICES = "devices"
    SUPPLEMENTS = "supplements"
    EXPOSURES = "exposures"


class ConsentPurpose(str, Enum):
    TREATMENT = "treatment"
    CARE_COORDINATION = "care_coordination"
    PAYER = "payer"
    RESEARCH = "research"
    EDUCATION = "education"


class ConsentGranteeType(str, Enum):
    PERSON = "person"
    ORGANISATION = "organisation"
    APP = "app"
    RESEARCH_STUDY = "research_study"


class ConsentGrantStatus(str, Enum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class ConsentOutcome(str, Enum):
    PERMIT = "permit"
    DENY = "deny"


# Lifecycle / producer source labels → consent categories enforced at the platform hook.
SOURCE_CATEGORY_TO_CONSENT: Dict[str, str] = {
    "clinical_documentation": ConsentDataCategory.CLINICAL.value,
    "laboratory": ConsentDataCategory.LABS.value,
    "imaging": ConsentDataCategory.IMAGING.value,
    "genomics": ConsentDataCategory.GENOMICS.value,
    "wearable": ConsentDataCategory.DEVICES.value,
    "patient_companion": ConsentDataCategory.CLINICAL.value,
    "patient_diary": ConsentDataCategory.DEVICES.value,
    "federated_aggregate": ConsentDataCategory.CLINICAL.value,
}

PURPOSE_TO_CONSENT: Dict[str, str] = {
    "direct_patient_care": ConsentPurpose.TREATMENT.value,
    "patient_reported_outcome": ConsentPurpose.TREATMENT.value,
    "review_germline_laboratory_evidence": ConsentPurpose.TREATMENT.value,
    "optional_device_diary_sharing": ConsentPurpose.CARE_COORDINATION.value,
    "cohort_completeness_assessment": ConsentPurpose.RESEARCH.value,
}

CONSENT_TO_SOURCE_CATEGORY: Dict[str, str] = {
    ConsentDataCategory.CLINICAL.value: "clinical_documentation",
    ConsentDataCategory.LABS.value: "laboratory",
    ConsentDataCategory.IMAGING.value: "imaging",
    ConsentDataCategory.GENOMICS.value: "genomics",
    ConsentDataCategory.DEVICES.value: "wearable",
    ConsentDataCategory.LIFESTYLE.value: "patient_companion",
    ConsentDataCategory.MENTAL_HEALTH.value: "clinical_documentation",
    ConsentDataCategory.SUD_PART2.value: "clinical_documentation",
    ConsentDataCategory.SUPPLEMENTS.value: "clinical_documentation",
    ConsentDataCategory.EXPOSURES.value: "clinical_documentation",
}

CONSENT_TO_LIFECYCLE_PURPOSE: Dict[str, str] = {
    ConsentPurpose.TREATMENT.value: "direct_patient_care",
    ConsentPurpose.CARE_COORDINATION.value: "direct_patient_care",
    ConsentPurpose.PAYER.value: "direct_patient_care",
    ConsentPurpose.RESEARCH.value: "cohort_completeness_assessment",
    ConsentPurpose.EDUCATION.value: "patient_reported_outcome",
}


def normalize_consent_category(category: str) -> str:
    raw = (category or "").strip().lower()
    if not raw:
        return ""
    if raw in {c.value for c in ConsentDataCategory}:
        return raw
    return SOURCE_CATEGORY_TO_CONSENT.get(raw, raw)


def normalize_consent_purpose(purpose: str) -> str:
    raw = (purpose or "").strip().lower()
    if not raw:
        return ""
    if raw in {p.value for p in ConsentPurpose}:
        return raw
    return PURPOSE_TO_CONSENT.get(raw, raw)


@dataclass(frozen=True)
class ConsentGrant:
    grant_id: str
    patient_ref: str
    grantee_type: ConsentGranteeType
    grantee_ref: str
    categories: FrozenSet[str]
    purposes: FrozenSet[str]
    valid_from: str
    valid_to: Optional[str]
    status: ConsentGrantStatus
    revoked_at: Optional[str] = None
    recorded_at: str = ""
    issuer_patient_actor_id: str = ""

    def is_effective_at(self, instant_iso: str) -> bool:
        if self.status != ConsentGrantStatus.ACTIVE:
            return False
        if self.revoked_at and instant_iso >= self.revoked_at:
            return False
        if instant_iso < self.valid_from:
            return False
        if self.valid_to and instant_iso >= self.valid_to:
            return False
        return True

    def matches_grantee(self, actor_id: str) -> bool:
        return (actor_id or "").strip() == (self.grantee_ref or "").strip()

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "patient_ref": self.patient_ref,
            "grantee": {
                "type": self.grantee_type.value,
                "ref": self.grantee_ref,
            },
            "categories": sorted(self.categories),
            "purposes": sorted(self.purposes),
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "status": self.status.value,
            "revoked_at": self.revoked_at,
            "recorded_at": self.recorded_at,
        }


@dataclass(frozen=True)
class ConsentDecision:
    """Platform hook outcome — permit only when an active patient grant covers category and purpose."""

    outcome: ConsentOutcome
    reason: str
    grant_id: Optional[str] = None
    normalized_category: str = ""
    normalized_purpose: str = ""

    @property
    def allowed(self) -> bool:
        return self.outcome == ConsentOutcome.PERMIT

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "outcome": self.outcome.value,
            "reason": self.reason,
            "grant_id": self.grant_id,
            "category": self.normalized_category,
            "purpose": self.normalized_purpose,
        }


@dataclass(frozen=True)
class ConsentAccessLogEntry:
    entry_id: str
    patient_ref: str
    accessor_actor_id: str
    category: str
    purpose: str
    grant_id: Optional[str]
    occurred_at: str
    reason: str = field(default="permitted_access")

    def to_public_dict(self) -> Dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "patient_ref": self.patient_ref,
            "accessor_actor_id": self.accessor_actor_id,
            "category": self.category,
            "purpose": self.purpose,
            "grant_id": self.grant_id,
            "occurred_at": self.occurred_at,
            "reason": self.reason,
        }


def consent_categories_list(values: Sequence[str]) -> FrozenSet[str]:
    out = {normalize_consent_category(v) for v in values if (v or "").strip()}
    return frozenset(c for c in out if c)


def consent_purposes_list(values: Sequence[str]) -> FrozenSet[str]:
    out = {normalize_consent_purpose(v) for v in values if (v or "").strip()}
    return frozenset(p for p in out if p)
