"""Care-team operational episode records — distinct from research cohort and silent-pilot eval rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Dict, List, Optional


class WorkflowPhase(StrEnum):
    ELAPSED = "elapsed_workflow"
    WAIT_INTAKE = "wait_source_intake"
    WAIT_RECOVERY = "wait_system_recovery"
    PAUSED = "paused"


@dataclass
class EpisodeMilestone:
    kind: str
    occurred_at: str
    recorded_at: str

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "occurred_at": self.occurred_at, "recorded_at": self.recorded_at}


@dataclass
class EpisodeReferral:
    referral_id: str
    from_team_id: str
    to_team_id: str
    proposed_at: str
    accepted_at: Optional[str] = None
    cancelled_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "referral_id": self.referral_id,
            "from_team_id": self.from_team_id,
            "to_team_id": self.to_team_id,
            "proposed_at": self.proposed_at,
            "accepted_at": self.accepted_at,
            "cancelled_at": self.cancelled_at,
        }


@dataclass
class OwnershipEvent:
    from_owner_id: str
    to_owner_id: str
    occurred_at: str
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "from_owner_id": self.from_owner_id,
            "to_owner_id": self.to_owner_id,
            "occurred_at": self.occurred_at,
            "reason": self.reason,
        }


@dataclass
class PatientExchange:
    exchange_id: str
    direction: str
    occurred_at: str
    reviewed_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "exchange_id": self.exchange_id,
            "direction": self.direction,
            "occurred_at": self.occurred_at,
            "reviewed_at": self.reviewed_at,
        }


@dataclass
class VerifiedClosureEvidence:
    evidence_id: str
    verified_at: str
    invalidated_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "verified_at": self.verified_at,
            "invalidated_at": self.invalidated_at,
        }


@dataclass
class WorkflowTransitionRecord:
    transition_id: str
    action: str
    occurred_at: str
    actor_id: str
    phase: str
    elapsed_workflow_ms: int = 0
    wait_intake_ms: int = 0
    wait_recovery_ms: int = 0
    paused: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transition_id": self.transition_id,
            "action": self.action,
            "occurred_at": self.occurred_at,
            "actor_id": self.actor_id,
            "phase": self.phase,
            "elapsed_workflow_ms": self.elapsed_workflow_ms,
            "wait_intake_ms": self.wait_intake_ms,
            "wait_recovery_ms": self.wait_recovery_ms,
            "paused": self.paused,
        }


@dataclass
class OperationalEpisode:
    episode_id: str
    service_line_id: str
    patient_ref: str
    logical_obligation_key: str
    care_team_id: str
    accountable_owner_id: str
    status: str
    due_at: str
    opened_at: str
    snapshot_at: str
    milestones: List[EpisodeMilestone] = field(default_factory=list)
    referrals: List[EpisodeReferral] = field(default_factory=list)
    ownership_events: List[OwnershipEvent] = field(default_factory=list)
    patient_exchanges: List[PatientExchange] = field(default_factory=list)
    closure_evidence: List[VerifiedClosureEvidence] = field(default_factory=list)
    transitions: List[WorkflowTransitionRecord] = field(default_factory=list)
    coverage_gaps: List[str] = field(default_factory=list)
    provenance: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "service_line_id": self.service_line_id,
            "patient_ref": self.patient_ref,
            "logical_obligation_key": self.logical_obligation_key,
            "care_team_id": self.care_team_id,
            "accountable_owner_id": self.accountable_owner_id,
            "status": self.status,
            "due_at": self.due_at,
            "opened_at": self.opened_at,
            "snapshot_at": self.snapshot_at,
            "milestones": [m.to_dict() for m in self.milestones],
            "referrals": [r.to_dict() for r in self.referrals],
            "ownership_events": [o.to_dict() for o in self.ownership_events],
            "patient_exchanges": [p.to_dict() for p in self.patient_exchanges],
            "closure_evidence": [c.to_dict() for c in self.closure_evidence],
            "transitions": [t.to_dict() for t in self.transitions],
            "coverage_gaps": list(self.coverage_gaps),
            "provenance": self.provenance,
        }


@dataclass
class MetricDefinition:
    metric_id: str
    formula: str
    denominator_description: str
    time_window_days: int
    policy_version: str
    unit: str
    paused_handling: str
    missing_handling: str
    unresolved_handling: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "formula": self.formula,
            "denominator": self.denominator_description,
            "time_window_days": self.time_window_days,
            "policy_version": self.policy_version,
            "unit": self.unit,
            "paused_handling": self.paused_handling,
            "missing_handling": self.missing_handling,
            "unresolved_handling": self.unresolved_handling,
        }


@dataclass
class MetricResult:
    metric_id: str
    numerator: float
    denominator: float
    headline_value: Optional[str]
    unit: str
    completion_state: str
    missing_data_limitation: Optional[str]
    coverage_gap_count: int
    definition: MetricDefinition
    workflow_time_totals: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric_id": self.metric_id,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "headline_value": self.headline_value,
            "unit": self.unit,
            "completion_state": self.completion_state,
            "missing_data_limitation": self.missing_data_limitation,
            "coverage_gap_count": self.coverage_gap_count,
            "definition": self.definition.to_dict(),
            "workflow_time_totals": dict(self.workflow_time_totals),
        }