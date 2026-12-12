"""Typed MEDX model gateway contract — all clinician-facing inference crosses this boundary."""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class DataClassification(str, Enum):
    """Data handling tier for egress policy — PHI is never sent external without BAA + retention controls."""

    SYNTHETIC = "SYNTHETIC"
    DEIDENTIFIED = "DEIDENTIFIED"
    LIMITED_DATASET = "LIMITED_DATASET"
    PHI = "PHI"


class ProviderKind(str, Enum):
    INTERNAL_S3M = "INTERNAL_S3M"
    EXTERNAL_API = "EXTERNAL_API"


GatewayStatus = Literal["ok", "abstained", "blocked", "error", "timeout"]


class GatewayMessage(BaseModel):
    role: Literal["system", "user"]
    content: str = Field(..., min_length=1, max_length=512_000)


class GatewayRequest(BaseModel):
    request_id: str = Field(..., min_length=1, max_length=128)
    tenant_id: str = Field(..., min_length=1, max_length=128)
    task_id: str = Field(..., min_length=1, max_length=128)
    purpose: str = Field(..., min_length=1, max_length=256)
    data_classification: DataClassification
    messages: List[GatewayMessage] = Field(..., min_length=1)
    response_schema: Optional[Dict[str, Any]] = None
    max_output_tokens: int = Field(default=1024, ge=1, le=128_000)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    deadline_ms: int = Field(default=30_000, ge=100, le=600_000)
    evidence_refs: List[str] = Field(default_factory=list)
    deidentification_attestation_id: Optional[str] = Field(default=None, max_length=256)
    deidentified_payload_sha256: Optional[str] = Field(default=None, min_length=64, max_length=64)
    preferred_engine_id: Optional[str] = Field(default=None, max_length=128)
    execution_gate_preapproved: bool = False
    patient_ref: str = Field(default="synthetic", max_length=128)
    prompt_template_id: str = Field(default="", max_length=128)
    inputs_ref: str = Field(default="", max_length=256)
    age_band: str = Field(default="unspecified", max_length=32)
    sex: str = Field(default="unspecified", max_length=32)
    language: str = Field(default="en", max_length=16)

    @field_validator("evidence_refs")
    @classmethod
    def _normalize_evidence_refs(cls, value: List[str]) -> List[str]:
        return [r.strip() for r in value if r and r.strip()]


class TokenUsage(BaseModel):
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)


class GatewayResponse(BaseModel):
    request_id: str
    provider_id: str = ""
    model_id: str = ""
    model_revision: str = ""
    provider_kind: Optional[ProviderKind] = None
    content: str = ""
    parsed: Optional[Dict[str, Any]] = None
    citations: List[str] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    cost_usd: Decimal = Field(default=Decimal("0"))
    latency_ms: int = Field(default=0, ge=0)
    status: GatewayStatus
    block_reason: str = ""
    draft_label: str = "DRAFT — clinician review required"
