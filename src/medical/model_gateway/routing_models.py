"""Task routing models — provider selection and dual-run arbitration (separate from invoke contract)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Dict, List, Optional

from src.medical.config import load_model_routing_config


class RoutingStrategy(StrEnum):
    PRIMARY_WITH_FALLBACK = "primary_with_fallback"
    DUAL_RUN_ARBITRATE = "dual_run_arbitrate"


class GatewayRequestStatus(StrEnum):
    COMPLETED = "completed"
    FALLBACK_USED = "fallback_used"
    NO_ELIGIBLE_PROVIDER = "no_eligible_provider"
    DISAGREEMENT_CLINICIAN_ADJUDICATION_REQUIRED = "disagreement_clinician_adjudication_required"
    FAILED = "failed"


@dataclass(frozen=True)
class CandidateConstraints:
    max_cost_usd_per_call: float
    max_latency_ms: int
    required_data_class_support: frozenset[str]
    min_eval_score: float


@dataclass(frozen=True)
class RoutingCandidate:
    provider_id: str
    constraints: CandidateConstraints


@dataclass(frozen=True)
class TaskRoutingSpec:
    task_id: str
    strategy: RoutingStrategy
    candidates: List[RoutingCandidate]
    dual_run_provider_ids: Optional[List[str]] = None


@dataclass
class ProviderExecutionResult:
    provider_id: str
    succeeded: bool
    latency_ms: int
    cost_usd: float
    validated_output: Optional[Dict[str, Any]] = None
    error_code: Optional[str] = None
    provenance: Dict[str, Any] = field(default_factory=dict)


@dataclass
class GatewayRouteContext:
    tenant_id: str
    task_id: str
    data_class: str
    patient_id: str
    request_id: str
    evidence_snapshot_id: str = ""
    checkpoint: str = ""
    snapshot_revision_keys: List[str] = field(default_factory=list)
    task_required_subjects: List[str] = field(default_factory=list)


def routing_policy_version() -> str:
    doc = load_model_routing_config()
    return str(doc.get("policy_version") or "medx.model_gateway.routing.v1")