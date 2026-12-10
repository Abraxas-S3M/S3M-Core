"""External provider egress policy — fail closed on PHI without BAA and ZDR."""

from __future__ import annotations

from typing import Optional

from src.medical.model_gateway.config import ProviderPolicyConfig
from src.medical.model_gateway.types import MedxDataClass


def evaluate_provider_data_policy(
    policy: ProviderPolicyConfig,
    data_class: MedxDataClass,
) -> Optional[str]:
    """
    Return a denial reason when the request must not leave the boundary; None when allowed.

    xAI enterprise terms require BAA and ZDR-enabled API before HIPAA PHI may be sent; this
    gate enforces those flags before any httpx call.
    """
    if data_class not in policy.allowed_data_classes:
        return f"data_class {data_class.value} not in provider allowed_data_classes"

    if data_class == MedxDataClass.PHI:
        if not policy.baa_executed:
            return "PHI blocked: baa_executed is false"
        if not policy.zero_data_retention:
            return "PHI blocked: zero_data_retention is false"

    return None