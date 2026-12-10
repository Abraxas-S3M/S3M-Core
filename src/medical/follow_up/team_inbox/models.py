"""Team inbox work items — pending reason vs due time, referrals, escalation milestones."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class PendingReason(str, Enum):
    """Why work is waiting — orthogonal to when it is due."""

    UNASSIGNED = "unassigned"
    OPEN_REFERRAL = "open_referral"
    DUE_FOLLOW_UP = "due_follow_up"
    AWAITING_PATIENT_RESPONSE = "awaiting_patient_response"
    NEEDS_ACKNOWLEDGMENT = "needs_acknowledgment"
    PENDING_TRANSFER = "pending_transfer"
    ESCALATED = "escalated"


class TeamInboxTransitionKind(str, Enum):
    """Separate from obligation transfer/review transitions."""

    TIME_ESCALATION = "time_escalation"
    COVERAGE_HANDOFF = "coverage_handoff"
    REFERRAL_OPENED = "referral_opened"
    REFERRAL_COVERED = "referral_covered"
    URGENCY_RECORDED = "urgency_recorded"


class ReferralStatus(str, Enum):
    OPEN = "open"
    COVERED = "covered"
    CLOSED = "closed"


@dataclass
class TeamReferral:
    referral_id: str
    obligation_id: str
    patient_id: str
    department_id: str
    origin_team_id: str
    origin_accountable_owner_id: str
    target_team_id: str
    status: ReferralStatus
    opened_at: str
    opened_by_actor_id: str
    covered_by_actor_id: Optional[str] = None
    covered_at: Optional[str] = None
    history: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "referral_id": self.referral_id,
            "obligation_id": self.obligation_id,
            "patient_id": self.patient_id,
            "department_id": self.department_id,
            "origin_team_id": self.origin_team_id,
            "origin_accountable_owner_id": self.origin_accountable_owner_id,
            "target_team_id": self.target_team_id,
            "status": self.status.value,
            "opened_at": self.opened_at,
            "opened_by_actor_id": self.opened_by_actor_id,
            "covered_by_actor_id": self.covered_by_actor_id,
            "covered_at": self.covered_at,
            "history": list(self.history),
        }


@dataclass
class EscalationMilestone:
    milestone_id: str
    obligation_id: str
    fire_at: str
    urgency_label: str
    applied_at: Optional[str] = None
    applied_escalation_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "milestone_id": self.milestone_id,
            "obligation_id": self.obligation_id,
            "fire_at": self.fire_at,
            "urgency_label": self.urgency_label,
            "applied_at": self.applied_at,
            "applied_escalation_id": self.applied_escalation_id,
        }


@dataclass
class TeamInboxTransition:
    transition_id: str
    obligation_id: str
    kind: TeamInboxTransitionKind
    actor_id: str
    occurred_at: str
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "obligation_id": self.obligation_id,
            "kind": self.kind.value,
            "actor_id": self.actor_id,
            "occurred_at": self.occurred_at,
            "detail": dict(self.detail),
        }


@dataclass
class TeamWorkItem:
    """One queue row with explainable priority."""

    work_item_id: str
    obligation_id: str
    patient_id: str
    source_id: str
    accountable_owner_id: str
    covering_actor_id: str
    pending_reasons: List[PendingReason]
    due_at: str
    why_open: str
    recorded_urgency: Optional[str]
    priority_rank: int
    priority_explanation: str
    referral_id: Optional[str] = None
    companion_request_id: Optional[str] = None
    obligation_revision: int = 1
    obligation_status: str = "open"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "work_item_id": self.work_item_id,
            "obligation_id": self.obligation_id,
            "patient_id": self.patient_id,
            "source_id": self.source_id,
            "accountable_owner_id": self.accountable_owner_id,
            "covering_actor_id": self.covering_actor_id,
            "pending_reasons": [r.value for r in self.pending_reasons],
            "due_at": self.due_at,
            "why_open": self.why_open,
            "recorded_urgency": self.recorded_urgency,
            "priority_rank": self.priority_rank,
            "priority_explanation": self.priority_explanation,
            "referral_id": self.referral_id,
            "companion_request_id": self.companion_request_id,
            "obligation_revision": self.obligation_revision,
            "obligation_status": self.obligation_status,
        }