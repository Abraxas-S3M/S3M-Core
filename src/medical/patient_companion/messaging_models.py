"""Versioned patient-facing templates, outbound messages, and delivery receipts (synthetic demo)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class TemplateApprovalStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"


class OutboundMessageStatus(str, Enum):
    PENDING_DELIVERY = "pending_delivery"
    STALE_NEEDS_REVIEW = "stale_needs_review"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class CareEpisodePhase(str, Enum):
    """Patient-visible synthetic care episode milestones."""

    REQUEST_FOR_UPDATE = "request_for_update"
    RESPONSE_RECEIVED = "response_received"
    UNDER_REVIEW = "under_review"
    FOLLOW_UP_COMPLETE = "follow_up_complete"


@dataclass
class ClinicalSourceRevision:
    source_id: str
    revision: int
    language: str
    linked_record_id: str
    wording: str
    created_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "revision": self.revision,
            "language": self.language,
            "linked_record_id": self.linked_record_id,
            "wording": self.wording,
            "created_at": self.created_at,
        }


@dataclass
class PatientMessageTemplateVersion:
    template_version_id: str
    template_key: str
    version: int
    language: str
    intended_use: str
    approving_role: str
    effective_at: str
    status: TemplateApprovalStatus
    clinical_source_id: str
    clinical_source_revision: int
    body: str
    translation_of_language: Optional[str] = None
    approved_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "template_version_id": self.template_version_id,
            "template_key": self.template_key,
            "version": self.version,
            "language": self.language,
            "intended_use": self.intended_use,
            "approving_role": self.approving_role,
            "effective_at": self.effective_at,
            "status": self.status.value,
            "clinical_source_id": self.clinical_source_id,
            "clinical_source_revision": self.clinical_source_revision,
            "body": self.body,
            "translation_of_language": self.translation_of_language,
            "approved_at": self.approved_at,
        }


@dataclass
class OutboundPatientMessage:
    """Clinician-approved content awaiting or after simulated delivery — not external SMS."""

    message_id: str
    patient_id: str
    episode_id: str
    template_version_id: str
    clinical_source_id: str
    clinical_source_revision: int
    status: OutboundMessageStatus
    created_at: str
    information_request_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message_id": self.message_id,
            "patient_id": self.patient_id,
            "episode_id": self.episode_id,
            "template_version_id": self.template_version_id,
            "clinical_source_id": self.clinical_source_id,
            "clinical_source_revision": self.clinical_source_revision,
            "status": self.status.value,
            "created_at": self.created_at,
            "information_request_id": self.information_request_id,
        }


@dataclass
class SimulatedDeliveryReceipt:
    """Immutable record of exact language and text the patient companion displayed."""

    delivery_id: str
    message_id: str
    delivery_key: str
    delivered_at: str
    language_shown: str
    text_shown: str
    used_fallback: bool
    language_preference_at_delivery: str
    sharing_scopes_active: List[str] = field(default_factory=list)
    template_version_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "delivery_id": self.delivery_id,
            "message_id": self.message_id,
            "delivery_key": self.delivery_key,
            "delivered_at": self.delivered_at,
            "language_shown": self.language_shown,
            "text_shown": self.text_shown,
            "used_fallback": self.used_fallback,
            "language_preference_at_delivery": self.language_preference_at_delivery,
            "sharing_scopes_active": list(self.sharing_scopes_active),
            "template_version_id": self.template_version_id,
        }


@dataclass
class PatientLanguagePreference:
    patient_id: str
    language: str
    updated_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "patient_id": self.patient_id,
            "language": self.language,
            "updated_at": self.updated_at,
        }