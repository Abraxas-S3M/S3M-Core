"""Referral state and operational event records."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ReferralState(str, Enum):
    PREPARED = "prepared"
    APPROVED = "approved"
    DELIVERY_PENDING = "delivery_pending"
    PENDING_RECEIVING_ACCEPTANCE = "pending_receiving_acceptance"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"
    CLOSED = "closed"


class ReferralOperationalEvent(str, Enum):
    REFERRAL_PREPARED = "referral_prepared"
    REFERRAL_APPROVED = "referral_approved"
    DELIVERY_ACKNOWLEDGED = "delivery_acknowledged"
    RECEIVING_TEAM_ACCEPTED = "receiving_team_accepted"
    INFORMATION_REQUESTED = "information_requested"
    DECLINED = "declined"
    CLOSED = "closed"


@dataclass
class ReferralRecord:
    referral_id: str
    episode_id: str
    tenant_id: str
    patient_id: str
    obligation_id: str
    finding_id: str
    case_id: str
    case_checkpoint_id: str
    sending_team_id: str
    sending_owner_id: str
    receiving_team_id: str
    receiving_owner_id: str
    destination_id: str
    state: ReferralState
    revision: int
    summary_stale: bool
    export_draft_id: str
    export_draft_version: int
    export_approval_id: Optional[str]
    delivery_id: Optional[str]
    delivery_acknowledged: bool
    evidence_summary_digest: str
    accepted_handoff_digest: Optional[str]
    accountable_team_id: str
    accountable_owner_id: str
    created_at: str
    updated_at: str
    linked_impact_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "referral_id": self.referral_id,
            "episode_id": self.episode_id,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "obligation_id": self.obligation_id,
            "finding_id": self.finding_id,
            "case_id": self.case_id,
            "case_checkpoint_id": self.case_checkpoint_id,
            "sending_team_id": self.sending_team_id,
            "sending_owner_id": self.sending_owner_id,
            "receiving_team_id": self.receiving_team_id,
            "receiving_owner_id": self.receiving_owner_id,
            "destination_id": self.destination_id,
            "state": self.state.value,
            "revision": self.revision,
            "summary_stale": self.summary_stale,
            "export_draft_id": self.export_draft_id,
            "export_draft_version": self.export_draft_version,
            "export_approval_id": self.export_approval_id,
            "delivery_id": self.delivery_id,
            "delivery_acknowledged": self.delivery_acknowledged,
            "evidence_summary_digest": self.evidence_summary_digest,
            "accepted_handoff_digest": self.accepted_handoff_digest,
            "accountable_team_id": self.accountable_team_id,
            "accountable_owner_id": self.accountable_owner_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "linked_impact_ids": list(self.linked_impact_ids),
        }


@dataclass
class ReferralEvent:
    event_id: str
    referral_id: str
    event_type: ReferralOperationalEvent
    actor_id: str
    occurred_at: str
    accountable_team_id: str
    accountable_owner_id: str
    evidence_summary_digest: str
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "referral_id": self.referral_id,
            "event_type": self.event_type.value,
            "actor_id": self.actor_id,
            "occurred_at": self.occurred_at,
            "accountable_team_id": self.accountable_team_id,
            "accountable_owner_id": self.accountable_owner_id,
            "evidence_summary_digest": self.evidence_summary_digest,
            "detail": dict(self.detail),
        }