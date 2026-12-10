"""MEDX model gateway — routes inference by classification; fails closed on PHI egress."""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from src.medical.admission import evaluate_model_admission
from src.medical.model_gateway.models import (
    DataClassification,
    GatewayInvokeRequest,
    GatewayInvokeResult,
    TransportKind,
)
from src.medical.model_gateway.transports import (
    ExternalApiTransport,
    LocalDeterministicTransport,
    LocalGpuTransport,
    TransportAdapter,
)


class PhiExternalTransportDenied(RuntimeError):
    """Raised when PHI-classified work would cross a vendor API boundary."""


class GatewayPolicyDenied(RuntimeError):
    """Raised when admission or transport policy blocks invoke."""


class MedxModelGateway:
    """
    Sovereign model invoke router for MEDX clinical tasks.

    Model output is clinical *data* for human review, never shell instructions.
    No tool-use path exists for autonomous orders on this surface.
    """

    def __init__(
        self,
        *,
        external_transport: Optional[ExternalApiTransport] = None,
    ) -> None:
        self._external = external_transport or ExternalApiTransport()
        self._local_det = LocalDeterministicTransport()
        self._local_gpu = LocalGpuTransport()

    @property
    def external_transport(self) -> ExternalApiTransport:
        return self._external

    def _adapter(self, kind: TransportKind) -> TransportAdapter:
        if kind == TransportKind.LOCAL_DETERMINISTIC:
            return self._local_det
        if kind == TransportKind.LOCAL_GPU:
            return self._local_gpu
        if kind == TransportKind.EXTERNAL_API:
            return self._external
        raise GatewayPolicyDenied(f"unknown_transport:{kind}")

    def _assert_policy(self, request: GatewayInvokeRequest) -> None:
        if request.classification == DataClassification.PHI and request.transport == TransportKind.EXTERNAL_API:
            raise PhiExternalTransportDenied("phi_forbidden_on_external_api")
        if request.transport == TransportKind.EXTERNAL_API and request.classification != DataClassification.SYNTHETIC:
            raise GatewayPolicyDenied("external_api_limited_to_synthetic_classification")
        if request.transport == TransportKind.LOCAL_GPU:
            verdict = evaluate_model_admission(request.model_id)
            if not verdict.inference_allowed:
                raise GatewayPolicyDenied("local_gpu_admission_denied")

    def invoke(self, request: GatewayInvokeRequest) -> GatewayInvokeResult:
        self._assert_policy(request)
        adapter = self._adapter(request.transport)
        payload = adapter.invoke(request)
        return GatewayInvokeResult(
            outcome="completed",
            transport=request.transport,
            model_id=request.model_id,
            detail=str(payload.get("detail") or payload.get("engine") or ""),
            output_text=str(payload.get("summary") or ""),
        )

    def try_invoke(self, request: GatewayInvokeRequest) -> GatewayInvokeResult:
        """Non-throwing path for fuzz tests and audit harnesses."""
        try:
            return self.invoke(request)
        except PhiExternalTransportDenied as exc:
            return GatewayInvokeResult(
                outcome="blocked",
                transport=request.transport,
                model_id=request.model_id,
                blocked_reason=str(exc),
                detail="phi_external_transport_denied",
            )
        except GatewayPolicyDenied as exc:
            return GatewayInvokeResult(
                outcome="blocked",
                transport=request.transport,
                model_id=request.model_id,
                blocked_reason=str(exc),
                detail="gateway_policy_denied",
            )


@lru_cache(maxsize=1)
def get_medx_model_gateway() -> MedxModelGateway:
    return MedxModelGateway()