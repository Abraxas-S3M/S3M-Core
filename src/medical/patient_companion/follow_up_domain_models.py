"""Domain types for patient-visible information requests and clinician-linked responses."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class InformationRequestStatus(str, Enum):
    ACTIVE = "active"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"


class PermittedResponseType(str, Enum):
    TEXT = "text"
    SYMPTOM_SCALE = "symptom_scale"
    DEVICE_DIARY = "device_diary"


class PatientResponseStatus(str, Enum):
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    RECORDED = "recorded"
    SUPERSEDED = "superseded"
    REJECTED_EXPIRED = "rejected_expired"


class PatientVisiblePhase(str, Enum):
    """Limited status surface for the patient companion UI — no clinician-only fields."""

    RECEIVED = "received"
    UNDER_REVIEW = "under_review"
    RECORDED = "recorded"


class SharingScope(str, Enum):
    DEVICE = "device"
    DIARY = "diary"


@dataclass
class InformationRequest:
    request_id: str
    obligation_id: str
    patient_id: str
    purpose: str
    permitted_response_type: PermittedResponseType
    issuing_actor_id: str
    due_at: str
    version: int
    patient_visible_wording: str
    status: InformationRequestStatus
    created_at: str
    updated_at: str
    clinician_notes: str = ""
    preferred_locale: str = "en"
    locale_wordings: Dict[str, str] = field(default_factory=dict)
    clinical_source_id: Optional[str] = None
    clinical_source_revision: Optional[int] = None
    template_version_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "request_id": self.request_id,
            "obligation_id": self.obligation_id,
            "patient_id": self.patient_id,
            "purpose": self.purpose,
            "permitted_response_type": self.permitted_response_type.value,
            "issuing_actor_id": self.issuing_actor_id,
            "due_at": self.due_at,
            "version": self.version,
            "patient_visible_wording": self.patient_visible_wording,
            "status": self.status.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "clinician_notes": self.clinician_notes,
            "preferred_locale": self.preferred_locale,
            "locale_wordings": dict(self.locale_wordings or {}),
            "clinical_source_id": self.clinical_source_id,
            "clinical_source_revision": self.clinical_source_revision,
            "template_version_id": self.template_version_id,
        }


@dataclass
class PatientResponse:
    response_id: str
    request_id: str
    obligation_id: str
    patient_id: str
    request_version: int
    response_revision: int
    body: str
    patient_actor_id: str
    status: PatientResponseStatus
    submitted_at: str
    language: str = "en"
    result_id: Optional[str] = None
    result_version: Optional[int] = None
    review_id: Optional[str] = None
    prior_review_snapshots: List[Dict[str, Any]] = field(default_factory=list)
    supersedes_response_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "response_id": self.response_id,
            "request_id": self.request_id,
            "obligation_id": self.obligation_id,
            "patient_id": self.patient_id,
            "request_version": self.request_version,
            "response_revision": self.response_revision,
            "body": self.body,
            "language": self.language,
            "patient_actor_id": self.patient_actor_id,
            "status": self.status.value,
            "submitted_at": self.submitted_at,
            "result_id": self.result_id,
            "result_version": self.result_version,
            "review_id": self.review_id,
            "prior_review_snapshots": list(self.prior_review_snapshots),
            "supersedes_response_id": self.supersedes_response_id,
        }


@dataclass
class SharingConsentGrant:
    grant_id: str
    patient_id: str
    scope: SharingScope
    purpose: str
    grant_version: int
    effective_at: str
    revoked_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "patient_id": self.patient_id,
            "scope": self.scope.value,
            "purpose": self.purpose,
            "grant_version": self.grant_version,
            "effective_at": self.effective_at,
            "revoked_at": self.revoked_at,
            "active": self.revoked_at is None,
        }