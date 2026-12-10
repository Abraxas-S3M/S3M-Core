"""Draft, approval binding, and durable delivery records for hospital summary export."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class DraftState(str, Enum):
    OPEN = "open"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    INVALIDATED = "invalidated"
    SENT = "sent"


class DeliveryState(str, Enum):
    PENDING = "pending"
    TRANSPORT_REJECTED = "transport_rejected"
    TRANSPORT_ACCEPTED = "transport_accepted"
    TRANSPORT_TIMEOUT = "transport_timeout"
    RECEIVER_DOWN = "receiver_down"
    APPLY_CONFIRMED = "apply_confirmed"
    APPLY_UNKNOWN = "apply_unknown"


class TransportOutcome(str, Enum):
    """Hospital accepted the HTTP/post body — not yet proof the chart was updated."""

    ACCEPTED = "transport_accepted"
    REJECTED = "transport_rejected"
    TIMEOUT = "transport_timeout"
    UNAVAILABLE = "receiver_unavailable"


class ApplyOutcome(str, Enum):
    CONFIRMED = "apply_confirmed"
    UNKNOWN = "apply_unknown"
    NOT_REQUESTED = "not_requested"


@dataclass
class SourceBinding:
    obligation_revision: int
    finding_revision: int
    workflow_finding_revision_id: Optional[str]
    case_checkpoint_id: str
    case_txn_serial: int
    source_versions_digest: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "obligation_revision": self.obligation_revision,
            "finding_revision": self.finding_revision,
            "workflow_finding_revision_id": self.workflow_finding_revision_id,
            "case_checkpoint_id": self.case_checkpoint_id,
            "case_txn_serial": self.case_txn_serial,
            "source_versions_digest": self.source_versions_digest,
        }


@dataclass
class FollowUpSummaryDraft:
    draft_id: str
    draft_version: int
    tenant_id: str
    case_id: str
    patient_id: str
    obligation_id: str
    finding_id: str
    finding_kind: str
    destination_id: str
    state: DraftState
    created_at: str
    created_by: str
    updated_at: str
    workbench_case_id: str
    case_checkpoint_id: str
    case_checkpoint_label: str
    accountable_owner_id: str
    follow_up_status: str
    reviewed_at: str
    review_decision: str
    reviewed_finding_summary: str
    unresolved_questions: List[str] = field(default_factory=list)
    source_versions: List[Dict[str, Any]] = field(default_factory=list)
    source_binding: Optional[SourceBinding] = None
    receiver_preview_digest: str = ""
    invalidation_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "draft_id": self.draft_id,
            "draft_version": self.draft_version,
            "tenant_id": self.tenant_id,
            "case_id": self.case_id,
            "patient_id": self.patient_id,
            "obligation_id": self.obligation_id,
            "finding_id": self.finding_id,
            "finding_kind": self.finding_kind,
            "destination_id": self.destination_id,
            "state": self.state.value,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "updated_at": self.updated_at,
            "workbench_case_id": self.workbench_case_id,
            "case_checkpoint_id": self.case_checkpoint_id,
            "case_checkpoint_label": self.case_checkpoint_label,
            "accountable_owner_id": self.accountable_owner_id,
            "follow_up_status": self.follow_up_status,
            "reviewed_at": self.reviewed_at,
            "review_decision": self.review_decision,
            "reviewed_finding_summary": self.reviewed_finding_summary,
            "unresolved_questions": list(self.unresolved_questions),
            "source_versions": list(self.source_versions),
            "source_binding": self.source_binding.to_dict() if self.source_binding else None,
            "receiver_preview_digest": self.receiver_preview_digest,
            "invalidation_reason": self.invalidation_reason,
        }


@dataclass
class SummaryExportApproval:
    approval_id: str
    draft_id: str
    draft_version: int
    destination_id: str
    case_checkpoint_id: str
    case_id: str
    actor_id: str
    approved_at: str
    source_binding: SourceBinding
    invalidated: bool = False
    invalidation_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "draft_id": self.draft_id,
            "draft_version": self.draft_version,
            "destination_id": self.destination_id,
            "case_checkpoint_id": self.case_checkpoint_id,
            "case_id": self.case_id,
            "actor_id": self.actor_id,
            "approved_at": self.approved_at,
            "source_binding": self.source_binding.to_dict(),
            "invalidated": self.invalidated,
            "invalidation_reason": self.invalidation_reason,
        }


@dataclass
class SummaryDeliveryRecord:
    delivery_id: str
    client_request_id: str
    draft_id: str
    draft_version: int
    approval_id: str
    destination_id: str
    tenant_id: str
    state: DeliveryState
    transport_outcome: TransportOutcome
    apply_outcome: ApplyOutcome
    receiver_message_id: Optional[str]
    created_at: str
    updated_at: str
    payload_digest: str
    receiver_ack: Optional[Dict[str, Any]] = None
    apply_ack: Optional[Dict[str, Any]] = None
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "delivery_id": self.delivery_id,
            "client_request_id": self.client_request_id,
            "draft_id": self.draft_id,
            "draft_version": self.draft_version,
            "approval_id": self.approval_id,
            "destination_id": self.destination_id,
            "tenant_id": self.tenant_id,
            "state": self.state.value,
            "transport_outcome": self.transport_outcome.value,
            "apply_outcome": self.apply_outcome.value,
            "receiver_message_id": self.receiver_message_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "payload_digest": self.payload_digest,
            "receiver_ack": self.receiver_ack,
            "apply_ack": self.apply_ack,
            "detail": dict(self.detail),
        }