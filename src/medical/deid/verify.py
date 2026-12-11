"""Re-export gateway attestation helpers (implementation lives in model_gateway.deid_attestation)."""

from src.medical.model_gateway.deid_attestation import (
    compute_gateway_payload_sha256,
    reset_deid_attestation_store_cache,
    verify_deidentification_attestation,
)

__all__ = [
    "compute_gateway_payload_sha256",
    "reset_deid_attestation_store_cache",
    "verify_deidentification_attestation",
]
