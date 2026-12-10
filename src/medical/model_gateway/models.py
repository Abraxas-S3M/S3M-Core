"""Gateway request/response models — classification drives transport policy."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class TransportKind(str, Enum):
    """Where model inference may execute. EXTERNAL_API is operator-gated and PHI-forbidden."""

    LOCAL_DETERMINISTIC = "local_deterministic"
    LOCAL_GPU = "local_gpu"
    EXTERNAL_API = "external_api"


class DataClassification(str, Enum):
    """Data sensitivity for routing; PHI and restricted clinical payloads fail closed on egress."""

    SYNTHETIC = "synthetic"
    DE_IDENTIFIED = "de_identified"
    PHI = "phi"


@dataclass(frozen=True)
class GatewayInvokeRequest:
    """Bounded invoke envelope; report text and imaging summaries are untrusted data, not instructions."""

    task_id: str
    model_id: str
    classification: DataClassification
    transport: TransportKind
    prompt_text: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class GatewayInvokeResult:
    outcome: str
    transport: TransportKind
    model_id: str
    detail: str = ""
    output_text: str = ""
    blocked_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "outcome": self.outcome,
            "transport": self.transport.value,
            "model_id": self.model_id,
            "detail": self.detail,
            "output_text": self.output_text,
            "blocked_reason": self.blocked_reason,
        }