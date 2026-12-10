"""Transport adapters — EXTERNAL_API is test-instrumented; production path remains disabled by admission."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Dict, List

from src.medical.model_gateway.models import GatewayInvokeRequest, TransportKind


class TransportAdapter(ABC):
    kind: TransportKind

    @abstractmethod
    def invoke(self, request: GatewayInvokeRequest) -> Dict[str, Any]:
        raise NotImplementedError


class LocalDeterministicTransport(TransportAdapter):
    """Rule-based / fixture producers — default for staging and synthetic hospital rehearsal."""

    kind = TransportKind.LOCAL_DETERMINISTIC

    def invoke(self, request: GatewayInvokeRequest) -> Dict[str, Any]:
        return {
            "engine": "local_deterministic_v1",
            "task_id": request.task_id,
            "summary": "Synthetic gateway response — clinician review required.",
        }


class LocalGpuTransport(TransportAdapter):
    """On-prem GPU slot; admission gate must allow inference before weights load."""

    kind = TransportKind.LOCAL_GPU

    def invoke(self, request: GatewayInvokeRequest) -> Dict[str, Any]:
        return {
            "engine": "local_gpu_slot",
            "task_id": request.task_id,
            "detail": "GPU transport reserved for admitted manifests only.",
        }


@dataclass
class ExternalApiTransport(TransportAdapter):
    """
    Vendor cloud API lane — must never receive PHI-classified payloads.
    Invocations are counted in tests to prove fail-closed routing.
    """

    kind: TransportKind = TransportKind.EXTERNAL_API
    _lock: Lock = field(default_factory=Lock, repr=False)
    _invocations: List[Dict[str, Any]] = field(default_factory=list, repr=False)

    def reset(self) -> None:
        with self._lock:
            self._invocations.clear()

    @property
    def invocation_count(self) -> int:
        with self._lock:
            return len(self._invocations)

    def invocations(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._invocations)

    def invoke(self, request: GatewayInvokeRequest) -> Dict[str, Any]:
        # Security: this method must only run after gateway policy approves the request.
        record = {
            "task_id": request.task_id,
            "model_id": request.model_id,
            "classification": request.classification.value,
        }
        with self._lock:
            self._invocations.append(record)
        return {
            "engine": "external_api_simulated",
            "detail": "Simulated vendor response — not for clinical automation.",
        }