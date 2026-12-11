"""Typed contracts for de-identification attestations (MG-01 gateway verification)."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List

from pydantic import BaseModel, Field


class DeidMethod(str, Enum):
    SAFE_HARBOR = "safe_harbor"
    EXPERT_DETERMINATION = "expert_determination"


class ResidualRiskCheck(BaseModel):
    """Post-deid scan outcome — high-confidence identifiers fail closed before attestation."""

    passed: bool
    entity_types: List[str] = Field(default_factory=list)
    scores: List[float] = Field(default_factory=list)
    detail: str = ""


class DeidAttestation(BaseModel):
    attestation_id: str = Field(..., min_length=8, max_length=128)
    method: DeidMethod
    tool_versions: Dict[str, str] = Field(default_factory=dict)
    config_sha256: str = Field(..., min_length=64, max_length=64)
    input_sha256: str = Field(..., min_length=64, max_length=64)
    output_sha256: str = Field(..., min_length=64, max_length=64)
    residual_risk_checks: ResidualRiskCheck
    created_at: str = Field(..., min_length=10, max_length=64)

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")
