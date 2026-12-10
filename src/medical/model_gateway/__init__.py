"""MEDX model gateway — single internal interface for all inference egress (contract only in Phase 1)."""

from src.medical.model_gateway.gateway import MedxModelGateway
from src.medical.model_gateway.models import (
    DataClassification,
    GatewayRequest,
    GatewayResponse,
    GatewayStatus,
    ProviderKind,
)
from src.medical.model_gateway.policy import EgressPolicy, load_egress_policy

__all__ = [
    "DataClassification",
    "EgressPolicy",
    "GatewayRequest",
    "GatewayResponse",
    "GatewayStatus",
    "MedxModelGateway",
    "ProviderKind",
    "load_egress_policy",
]