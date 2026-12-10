"""MEDX model gateway — invoke contract, routing, and bounded clinical NLP tasks."""

from src.medical.model_gateway.followup_runner import (
    FollowUpExtractionGateway,
    GatewayRunResult,
    run_extract_imaging_followup,
)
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
from src.medical.model_gateway.suite import run_medical_suite_offline_exercise
from src.medical.model_gateway.tasks import (
    TASK_EXTRACT_IMAGING_FOLLOWUP,
    FollowUpExtractionInput,
    FollowUpExtractionOutput,
)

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