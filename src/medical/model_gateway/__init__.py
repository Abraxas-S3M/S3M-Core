"""MEDX model gateway — sovereign routing; PHI must never leave on external API transport."""

from src.medical.model_gateway.gateway import MedxModelGateway, get_medx_model_gateway
from src.medical.model_gateway.models import (
    DataClassification,
    GatewayInvokeRequest,
    GatewayInvokeResult,
    TransportKind,
)
from src.medical.model_gateway.repo_secrets import scan_repo_for_credential_patterns
from src.medical.model_gateway.suite import run_medical_suite_offline_exercise

__all__ = [
    "DataClassification",
    "GatewayInvokeRequest",
    "GatewayInvokeResult",
    "MedxModelGateway",
    "TransportKind",
    "get_medx_model_gateway",
    "run_medical_suite_offline_exercise",
    "scan_repo_for_credential_patterns",
]