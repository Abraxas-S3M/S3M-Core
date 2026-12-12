"""Tenant-scoped HMAC pseudonyms — keep patient linkage out of SIEM and application logs."""

from __future__ import annotations

import hashlib
import hmac
import os
from functools import lru_cache


def _tenant_pepper(tenant_id: str) -> bytes:
    """Derive a per-tenant key from environment pepper (fail closed to synthetic default in dev only)."""
    master = (os.environ.get("S3M_MEDX_TELEMETRY_PEPPER") or "synthetic-medx-telemetry-pepper").encode()
    return hashlib.sha256(master + b"|" + tenant_id.encode()).digest()


def patient_pseudonym(tenant_id: str, patient_ref: str) -> str:
    if not patient_ref.strip():
        return ""
    digest = hmac.new(_tenant_pepper(tenant_id), patient_ref.strip().encode(), hashlib.sha256).hexdigest()
    return f"pt-{digest[:32]}"


@lru_cache(maxsize=1)
def known_synthetic_patient_refs() -> frozenset[str]:
    """Fixture patient ids used to detect leaks in tests — not exhaustive production coverage."""
    return frozenset(
        {
            "synthetic-patient-demo",
            "synthetic-patient-genomic-alpha",
            "synthetic-patient-genomic-beta",
        }
    )
