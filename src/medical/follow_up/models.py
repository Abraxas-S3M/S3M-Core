"""Domain models for findings, impacts, results, and clinician follow-up obligations."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ObligationStatus(str, Enum):
    OPEN = "open"
    PENDING_TRANSFER = "pending_transfer"
    CLOSED = "closed"


class ObligationAction(str, Enum):
    OPENED = "opened"
    ACKNOWLEDGE = "acknowledge"
    PROPOSE_TRANSFER = "propose_transfer"
    ACCEPT_TRANSFER = "accept_transfer"
    CANCEL_TRANSFER = "cancel_transfer"
    RESULT_ARRIVAL = "result_arrival"
    RESULT_REVIEW = "result_review"
    CLOSE = "close"
    REOPEN = "reopen"
    IMPACT_RECORDED = "impact_recorded"
    INFORMATION_REQUEST_ISSUED = "information_request_issued"
    INFORMATION_REQUEST_WITHDRAWN = "information_request_withdrawn"
    PATIENT_RESPONSE_RECEIVED = "patient_response_received"
    PATIENT_RESPONSE_REVIEWED = "patient_response_reviewed"


class ImpactKind(str, Enum):
    """Distinguishes amended recommendations from invalidated closure evidence."""

    FINDING_CONCLUSION_AMENDED = "finding_conclusion_amended"
    CLOSURE_RESULT_CORRECTED = "closure_result_corrected"
    CLOSURE_RESULT_WITHDRAWN = "closure_result_withdrawn"


class ReopenKind(str, Enum):
    RECOMMENDATION_CHANGED = "recommendation_changed"
    CLOSURE_INVALIDATED = "closure_invalidated"


@dataclass
class FindingRecord:
    """Persisted clinical finding (Prompt 03 analogue) — synthetic demo data only."""

    finding_id: str
    patient_id: str
    finding_type: str
    conclusion: str
    revision: int
    recommendation: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "patient_id": self.patient_id,
            "finding_type": self.finding_type,
            "conclusion": self.conclusion,
            "revision": self.revision,
            "recommendation": self.recommendation,
        }


@dataclass
class ImpactRecord:
    """Review impact tied to a finding revision (Prompt 04 analogue)."""

    impact_id: str
    finding_id: str
    patient_id: str
    kind: ImpactKind
    finding_revision: int
    summary: str
    prior_conclusion: Optional[str] = None
    new_conclusion: Optional[str] = None
    corrected_result_id: Optional[str] = None
    corrected_result_version: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "impact_id": self.impact_id,
            "finding_id": self.finding_id,
            "patient_id": self.patient_id,
            "kind": self.kind.value,
            "finding_revision": self.finding_revision,
            "summary": self.summary,
            "prior_conclusion": self.prior_conclusion,
            "new_conclusion": self.new_conclusion,
            "corrected_result_id": self.corrected_result_id,
            "corrected_result_version": self.corrected_result_version,
        }


@dataclass
class FollowUpResult:
    result_id: str
    patient_id: str
    finding_id: str
    result_version: int
    kind: str
    summary: str
    withdrawn: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "result_id": self.result_id,
            "patient_id": self.patient_id,
            "finding_id": self.finding_id,
            "result_version": self.result_version,
            "kind": self.kind,
            "summary": self.summary,
            "withdrawn": self.withdrawn,
        }


@dataclass
class ClosureEvidence:
    result_id: str
    result_version: int
    review_id: str
    reviewer_id: str
    reviewed_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "result_id": self.result_id,
            "result_version": self.result_version,
            "review_id": self.review_id,
            "reviewer_id": self.reviewer_id,
            "reviewed_at": self.reviewed_at,
        }


@dataclass
class PendingTransfer:
    proposed_owner_id: str
    proposed_by_id: str
    proposed_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "proposed_owner_id": self.proposed_owner_id,
            "proposed_by_id": self.proposed_by_id,
            "proposed_at": self.proposed_at,
        }


@dataclass
class ClinicianObligation:
    """One logical obligation per patient + finding + follow-up policy version."""

    obligation_id: str
    patient_id: str
    finding_id: str
    policy_id: str
    policy_version: int
    accountable_owner_id: str
    status: ObligationStatus
    revision: int
    due_at: str
    why_open: str
    linked_impact_ids: List[str] = field(default_factory=list)
    pending_transfer: Optional[PendingTransfer] = None
    closure_evidence: Optional[ClosureEvidence] = None
    prior_closure_snapshots: List[Dict[str, Any]] = field(default_factory=list)
    reopen_kind: Optional[ReopenKind] = None
    acknowledged_at: Optional[str] = None
    site_id: Optional[str] = None
    site_policy_release_ref: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "obligation_id": self.obligation_id,
            "patient_id": self.patient_id,
            "finding_id": self.finding_id,
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "accountable_owner_id": self.accountable_owner_id,
            "status": self.status.value,
            "revision": self.revision,
            "due_at": self.due_at,
            "why_open": self.why_open,
            "linked_impact_ids": list(self.linked_impact_ids),
            "pending_transfer": self.pending_transfer.to_dict() if self.pending_transfer else None,
            "closure_evidence": self.closure_evidence.to_dict() if self.closure_evidence else None,
            "prior_closure_snapshots": list(self.prior_closure_snapshots),
            "reopen_kind": self.reopen_kind.value if self.reopen_kind else None,
            "acknowledged_at": self.acknowledged_at,
            "site_id": self.site_id,
            "site_policy_release_ref": self.site_policy_release_ref,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "closure_requirements": {
                "eligible_result_kinds": [],
                "requires_same_patient_result": True,
                "requires_review_of_exact_result_version": True,
            },
        }


@dataclass
class ObligationTransition:
    transition_id: str
    obligation_id: str
    action: ObligationAction
    actor_id: str
    occurred_at: str
    from_revision: int
    to_revision: int
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "obligation_id": self.obligation_id,
            "action": self.action.value,
            "actor_id": self.actor_id,
            "occurred_at": self.occurred_at,
            "from_revision": self.from_revision,
            "to_revision": self.to_revision,
            "detail": dict(self.detail),
        }