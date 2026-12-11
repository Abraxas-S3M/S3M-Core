"""HTTP API for MEDX crypto-agility status (synthetic operators)."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException

from src.medical.crypto.algorithms import MedxCryptoSuite, algorithms_for_suite
from src.medical.crypto.liboqs_probe import liboqs_available
from src.medical.flags import medx_api_enabled

router = APIRouter(prefix="/crypto", tags=["MEDX Crypto Agility"])


def _ensure_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


@router.get("/suites")
async def list_crypto_suites() -> Dict[str, Any]:
    """DRAFT — clinician review required: operator reference for envelope suites."""
    _ensure_enabled()
    suites: List[Dict[str, Any]] = []
    for suite in MedxCryptoSuite:
        kem, aead, sig = algorithms_for_suite(suite)
        entry: Dict[str, Any] = {
            "suite_id": suite.value,
            "kem_algorithm": kem,
            "aead_algorithm": aead,
            "sig_algorithm": sig,
        }
        if suite == MedxCryptoSuite.HYBRID_PQ_V1:
            entry["liboqs_required"] = True
            entry["liboqs_available"] = liboqs_available()
        suites.append(entry)
    return {
        "draft_label": "DRAFT — clinician review required",
        "suites": suites,
    }
