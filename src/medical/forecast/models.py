"""Forecast ledger domain models — audit-friendly enums and serialized records."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ForecastRevisionCause(str, Enum):
    """Why a new forecast row exists while prior rows remain immutable."""

    INITIAL = "initial"
    NEW_EVIDENCE = "new_evidence"
    PRODUCER_VERSION = "producer_version"
    POLICY_VERSION = "policy_version"
    HORIZON_CHANGE = "horizon_change"


class OutcomeLinkageState(str, Enum):
    OBSERVED = "observed"
    NOT_YET_DUE = "not_yet_due"
    FOLLOW_UP_INCOMPLETE = "follow_up_incomplete"
    INAPPLICABLE = "inapplicable"


@dataclass(frozen=True)
class InputCoverage:
    """Which evidence families were visible at the fenced checkpoint."""

    observation_count: int
    binding_ids: List[int]
    missing_families: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observation_count": self.observation_count,
            "binding_ids": self.binding_ids,
            "missing_families": list(self.missing_families),
        }


@dataclass
class ForecastRecord:
    forecast_id: str
    tenant_id: str
    patient_id: str
    forecast_target: str
    horizon_days: int
    issued_at: str
    evidence_snapshot_id: str
    evidence_checkpoint_commit_seq: int
    producer_id: str
    producer_version: str
    policy_version: str
    input_coverage: InputCoverage
    score: Optional[float]
    abstention_reason: Optional[str]
    synthetic_cohort_id: str
    revision_cause: ForecastRevisionCause
    prior_evidence_checkpoint_commit_seq: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "forecast_id": self.forecast_id,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "forecast_target": self.forecast_target,
            "horizon_days": self.horizon_days,
            "issued_at": self.issued_at,
            "evidence_snapshot_id": self.evidence_snapshot_id,
            "evidence_checkpoint_commit_seq": self.evidence_checkpoint_commit_seq,
            "producer_id": self.producer_id,
            "producer_version": self.producer_version,
            "policy_version": self.policy_version,
            "input_coverage": self.input_coverage.to_dict(),
            "score": self.score,
            "abstention_reason": self.abstention_reason,
            "synthetic_cohort_id": self.synthetic_cohort_id,
            "revision_cause": self.revision_cause.value,
            "prior_evidence_checkpoint_commit_seq": self.prior_evidence_checkpoint_commit_seq,
            "synthetic_simulated_outcome": True,
        }