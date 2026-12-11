"""MG-01 de-identification attestation checks at external egress (fail closed)."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Optional, Sequence

from src.medical.deid.attestation import DeidAttestationStore
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest


def compute_gateway_payload_sha256(messages: Sequence[GatewayMessage]) -> str:
    payload = [{"role": m.role, "content": m.content} for m in messages]
    canonical = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def _default_store() -> DeidAttestationStore:
    return DeidAttestationStore()


def reset_deid_attestation_store_cache() -> None:
    _default_store.cache_clear()


def verify_deidentification_attestation(
    request: GatewayRequest,
    *,
    store: Optional[DeidAttestationStore] = None,
) -> Optional[str]:
    if request.data_classification != DataClassification.DEIDENTIFIED:
        return None
    att_id = str(request.deidentification_attestation_id or "").strip()
    if not att_id:
        return "missing_deidentification_attestation"
    ledger = store or _default_store()
    att = ledger.get(att_id)
    if att is None:
        return "invalid_deidentification_attestation"
    if not att.residual_risk_checks.passed:
        return "deidentification_residual_risk_failed"
    expected = str(request.deidentified_payload_sha256 or "").strip()
    payload_sha = expected or compute_gateway_payload_sha256(request.messages)
    if att.output_sha256 != payload_sha:
        return "deidentification_attestation_hash_mismatch"
    return None
