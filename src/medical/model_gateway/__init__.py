"""MEDX model gateway — invoke contract, routing, and bounded clinical NLP tasks."""

from __future__ import annotations

from typing import Any

from src.medical.model_gateway.gateway import MedxModelGateway, get_medx_model_gateway
from src.medical.model_gateway.models import (
    DataClassification,
    GatewayMessage,
    GatewayRequest,
    GatewayResponse,
    GatewayStatus,
    ProviderKind,
)
from src.medical.model_gateway.policy import EgressPolicy, load_egress_policy
from src.medical.model_gateway.repo_secrets import scan_repo_for_credential_patterns
from src.medical.model_gateway.routing_models import GatewayRequestStatus, RoutingStrategy
from src.medical.model_gateway.service import MedxModelGatewayService, get_medx_model_gateway_service
from src.medical.model_gateway.tasks import (
    TASK_EXTRACT_IMAGING_FOLLOWUP,
    FollowUpExtractionInput,
    FollowUpExtractionOutput,
)

# Lazy imports avoid loading suite/eval/runner (suite pulls synthetic_case.baseline → src.api.server).
_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "FollowUpExtractionGateway": ("src.medical.model_gateway.followup_runner", "FollowUpExtractionGateway"),
    "GatewayRunResult": ("src.medical.model_gateway.followup_runner", "GatewayRunResult"),
    "run_extract_imaging_followup": ("src.medical.model_gateway.followup_runner", "run_extract_imaging_followup"),
    "run_medical_suite_offline_exercise": (
        "src.medical.model_gateway.suite",
        "run_medical_suite_offline_exercise",
    ),
}

__all__ = [
    "DataClassification",
    "EgressPolicy",
    "FollowUpExtractionGateway",
    "FollowUpExtractionInput",
    "FollowUpExtractionOutput",
    "GatewayMessage",
    "GatewayRequest",
    "GatewayRequestStatus",
    "GatewayResponse",
    "GatewayRunResult",
    "GatewayStatus",
    "MedxModelGateway",
    "MedxModelGatewayService",
    "ProviderKind",
    "RoutingStrategy",
    "TASK_EXTRACT_IMAGING_FOLLOWUP",
    "get_medx_model_gateway",
    "get_medx_model_gateway_service",
    "load_egress_policy",
    "run_extract_imaging_followup",
    "run_medical_suite_offline_exercise",
    "scan_repo_for_credential_patterns",
]


def __getattr__(name: str) -> Any:
    if name not in _LAZY_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_path, attr = _LAZY_EXPORTS[name]
    import importlib

    module = importlib.import_module(module_path)
    value = getattr(module, attr)
    globals()[name] = value
    return value
