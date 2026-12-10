"""Care episode domain — grouping across encounters without mutating source workflow rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class EpisodeStatus(str, Enum):
    """Episode closure is independent of whether an individual visit finished."""

    OPEN = "open"
    CLOSED = "closed"


class MemberKind(str, Enum):
    ENCOUNTER = "encounter"
    REPORT = "report"
    FINDING = "finding"
    CLINICIAN_REVIEW = "clinician_review"
    OBLIGATION = "obligation"
    PATIENT_RESPONSE = "patient_response"
    FOLLOW_UP_RESULT = "follow_up_result"
    IMPACT = "impact"


class LinkBasis(str, Enum):
    """How a member entered the episode — audit trail for reviewers."""

    SOURCE_EVIDENCE = "source_evidence"
    REVIEWER_DECISION = "reviewer_decision"
    SYSTEM_INFERENCE = "system_inference"


class AssociationState(str, Enum):
    """Encounter and cross-resource association may be uncertain until reviewed."""

    CONFIRMED = "confirmed"
    MISSING_ENCOUNTER_ID = "missing_encounter_id"
    UNCERTAIN = "uncertain"


class MilestoneKind(str, Enum):
    REPORT_RECEIVED = "report_received"
    CLINICIAN_REVIEW = "clinician_review"
    OBLIGATION_OPENED = "obligation_opened"
    PATIENT_RESPONDED = "patient_responded"
    RESULT_ARRIVED = "result_arrived"
    OBLIGATION_CLOSED = "obligation_closed"
    OBLIGATION_REOPENED = "obligation_reopened"
    EPISODE_CLOSED = "episode_closed"
    LINK_REVERSED = "link_reversed"


@dataclass
class SourceRef:
    """Pointer reviewers use to open the authoritative upstream object."""

    store: str
    entity_type: str
    entity_id: str
    version: Optional[str] = None
    uri: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "store": self.store,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
        }
        if self.version is not None:
            out["version"] = self.version
        if self.uri is not None:
            out["uri"] = self.uri
        return out


@dataclass
class EpisodeLinkProvenance:
    basis: LinkBasis
    actor_id: Optional[str]
    recorded_at: str
    rationale: str
    source_ref: Optional[SourceRef] = None
    case_txn_serial: Optional[int] = None
    pet_commit_seq: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "basis": self.basis.value,
            "actor_id": self.actor_id,
            "recorded_at": self.recorded_at,
            "rationale": self.rationale,
            "source_ref": self.source_ref.to_dict() if self.source_ref else None,
            "case_txn_serial": self.case_txn_serial,
            "pet_commit_seq": self.pet_commit_seq,
        }


@dataclass
class CareEpisodeRecord:
    episode_id: str
    patient_id: str
    tenant_id: str
    kind: str
    title: str
    status: EpisodeStatus
    membership_revision: int
    case_id: Optional[str] = None
    closed_at: Optional[str] = None
    closure_basis: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "patient_id": self.patient_id,
            "tenant_id": self.tenant_id,
            "kind": self.kind,
            "title": self.title,
            "status": self.status.value,
            "membership_revision": self.membership_revision,
            "case_id": self.case_id,
            "closed_at": self.closed_at,
            "closure_basis": self.closure_basis,
        }


@dataclass
class EpisodeMemberLink:
    link_id: str
    episode_id: str
    membership_revision_added: int
    member_kind: MemberKind
    member_key: str
    association_state: AssociationState
    provenance: EpisodeLinkProvenance
    active: bool = True
    reversed_at: Optional[str] = None
    reversed_by: Optional[str] = None
    reversal_membership_revision: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "link_id": self.link_id,
            "episode_id": self.episode_id,
            "membership_revision_added": self.membership_revision_added,
            "member_kind": self.member_kind.value,
            "member_key": self.member_key,
            "association_state": self.association_state.value,
            "provenance": self.provenance.to_dict(),
            "active": self.active,
            "reversed_at": self.reversed_at,
            "reversed_by": self.reversed_by,
            "reversal_membership_revision": self.reversal_membership_revision,
        }


@dataclass
class TimelineEvent:
    event_id: str
    milestone: MilestoneKind
    at: str
    label: str
    why: str
    source_ref: SourceRef
    link_id: Optional[str] = None
    encounter_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "milestone": self.milestone.value,
            "at": self.at,
            "label": self.label,
            "why": self.why,
            "source_ref": self.source_ref.to_dict(),
            "link_id": self.link_id,
            "encounter_id": self.encounter_id,
        }


@dataclass
class EpisodeTimeline:
    episode: CareEpisodeRecord
    membership_revision: int
    milestones: List[TimelineEvent] = field(default_factory=list)
    open_obligations: List[Dict[str, Any]] = field(default_factory=list)
    unresolved_dependencies: List[Dict[str, Any]] = field(default_factory=list)
    visits: List[Dict[str, Any]] = field(default_factory=list)
    episode_closed: bool = False
    visit_completed_encounter_ids: List[str] = field(default_factory=list)
    narrative_summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "episode": self.episode.to_dict(),
            "membership_revision": self.membership_revision,
            "milestones": [m.to_dict() for m in self.milestones],
            "open_obligations": list(self.open_obligations),
            "unresolved_dependencies": list(self.unresolved_dependencies),
            "visits": list(self.visits),
            "episode_closed": self.episode_closed,
            "visit_completed_encounter_ids": list(self.visit_completed_encounter_ids),
            "narrative_summary": self.narrative_summary,
        }