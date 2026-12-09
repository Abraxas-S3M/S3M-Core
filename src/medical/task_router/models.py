"""Typed MEDX specialist routing request and durable run outcomes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional

from src.medical.config import load_task_router_config


@dataclass(frozen=True)
class MedxSpecialistTaskRequest:
    """Bounded routing intent — never carries credentials or model weights."""

    task_id: str
    purpose: str
    authorized_snapshot_id: str
    available_modalities: FrozenSet[str]
    policy_version: str
    tenant_id: str
    patient_id: str
    task_params: Dict[str, Any] = field(default_factory=dict)
    preferred_producer_id: Optional[str] = None
  # Explicit producer override for controlled-failure and fallback tests only.
    deadline_ms: Optional[int] = None
    cancel: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "purpose": self.purpose,
            "authorized_snapshot_id": self.authorized_snapshot_id,
            "available_modalities": sorted(self.available_modalities),
            "policy_version": self.policy_version,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "task_params": dict(self.task_params),
            "preferred_producer_id": self.preferred_producer_id,
            "deadline_ms": self.deadline_ms,
            "cancel": self.cancel,
        }


class RouteOutcome:
    """Reviewer-visible terminal states for specialist routing."""

    COMPLETED = "completed"
    ABSTAINED = "abstained"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    UNAVAILABLE_PRODUCER = "unavailable_producer"
    INADMISSIBLE_PRODUCER = "inadmissible_producer"
    INVALID_RESPONSE = "invalid_response"
    CANCELLED = "cancelled"
    DEADLINE_EXPIRED = "deadline_expired"
    PARTIAL_RESULTS = "partial_results"
    POLICY_DENIED = "policy_denied"


def default_policy_version() -> str:
    doc = load_task_router_config()
    return str(doc.get("policy_version") or "medx.task_router.v1")