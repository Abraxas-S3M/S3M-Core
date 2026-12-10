"""MEDX external model gateway — policy-gated outbound inference; synthetic-only until contracts exist."""

from src.medical.model_gateway.gateway import ModelGateway
from src.medical.model_gateway.types import (
    MedxDataClass,
    ProviderCompletionRequest,
    ProviderCompletionResult,
    ProviderHealth,
)

__all__ = [
    "MedxDataClass",
    "ModelGateway",
    "ProviderCompletionRequest",
    "ProviderCompletionResult",
    "ProviderHealth",
]