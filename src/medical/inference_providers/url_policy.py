"""Deprecated re-export — see model_gateway.providers.url_policy."""

from src.medical.model_gateway.providers.url_policy import (
    MedxVllmUrlPolicyError,
    is_private_or_allowed_host,
    validate_vllm_base_url,
)

__all__ = ["MedxVllmUrlPolicyError", "is_private_or_allowed_host", "validate_vllm_base_url"]
