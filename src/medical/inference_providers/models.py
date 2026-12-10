"""Pydantic config models for MEDX inference provider catalog entries."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


AdapterKind = Literal["openai_compatible", "vertex", "anthropic", "mg02"]


class ProviderPricing(BaseModel):
    input_per_mtok_usd: Optional[float] = None
    output_per_mtok_usd: Optional[float] = None


class ProviderEntry(BaseModel):
    """Single vendor entry from medx_inference_providers.yaml."""

    adapter: Optional[AdapterKind] = None
    enabled: bool = False
    allowed_data_classes: List[str] = Field(default_factory=lambda: ["SYNTHETIC"])
    baa_executed: bool = False
    zero_data_retention: bool = False
    residency: str = Field(..., min_length=1)
    denylisted: bool = False
    denylist_reason: Optional[str] = None
    pricing: ProviderPricing = Field(default_factory=ProviderPricing)
    connection: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("allowed_data_classes")
    @classmethod
    def _non_empty_classes(cls, value: List[str]) -> List[str]:
        cleaned = [str(v).strip() for v in value if str(v).strip()]
        if not cleaned:
            raise ValueError("allowed_data_classes must not be empty")
        return cleaned

    @model_validator(mode="after")
    def _denylist_and_adapter_rules(self) -> "ProviderEntry":
        if self.denylisted:
            if not str(self.denylist_reason or "").strip():
                raise ValueError("denylisted providers require denylist_reason")
        else:
            if str(self.denylist_reason or "").strip():
                raise ValueError("denylist_reason only allowed when denylisted is true")
            if self.adapter is None:
                raise ValueError("non-denylisted providers require adapter")
        return self


class ProviderCatalogDocument(BaseModel):
    version: int = Field(..., ge=1)
    domain: Literal["medx"] = "medx"
    providers: Dict[str, ProviderEntry]

    @model_validator(mode="after")
    def _require_providers(self) -> "ProviderCatalogDocument":
        if not self.providers:
            raise ValueError("providers map must not be empty")
        return self