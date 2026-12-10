"""Load MEDX model gateway YAML — allowlisted hosts and per-provider policy."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import yaml

from src.medical.model_gateway.types import MedxDataClass

_DEFAULT_CONFIG = Path("configs/medical/medx_model_gateway.yaml")


@dataclass(frozen=True)
class ModelPriceConfig:
    model_id: str
    input_per_million_usd: float
    output_per_million_usd: float
    long_context_input_multiplier: float = 2.0
    long_context_prompt_threshold: int = 200_000
    context_window_tokens: int = 1_048_576
    enabled: bool = False
    default: bool = False
    escalation: bool = False
    prices_verified_on: str = ""

    def estimate_cost_usd(self, *, prompt_tokens: int, completion_tokens: int) -> float:
        multiplier = (
            self.long_context_input_multiplier
            if prompt_tokens >= self.long_context_prompt_threshold
            else 1.0
        )
        input_cost = (prompt_tokens / 1_000_000) * self.input_per_million_usd * multiplier
        output_cost = (completion_tokens / 1_000_000) * self.output_per_million_usd
        return round(input_cost + output_cost, 8)


@dataclass(frozen=True)
class ProviderPolicyConfig:
    allowed_data_classes: Set[MedxDataClass]
    baa_executed: bool
    zero_data_retention: bool


@dataclass(frozen=True)
class ProviderConfig:
    provider_id: str
    provider_type: str
    base_url: str
    enabled: bool
    api_key_env: str
    policy: ProviderPolicyConfig
    models: List[ModelPriceConfig] = field(default_factory=list)
    supports_json_schema: bool = True
    connect_timeout_seconds: float = 10.0
    read_timeout_seconds: float = 120.0
    max_retries: int = 2

    def host(self) -> str:
        without_scheme = self.base_url.split("://", 1)[-1]
        return without_scheme.split("/", 1)[0].lower()

    def model_by_id(self, model_id: str) -> Optional[ModelPriceConfig]:
        for row in self.models:
            if row.model_id == model_id:
                return row
        return None

    def default_model(self) -> Optional[ModelPriceConfig]:
        for row in self.models:
            if row.default:
                return row
        for row in self.models:
            if row.enabled:
                return row
        return self.models[0] if self.models else None


@dataclass(frozen=True)
class ModelGatewayConfig:
    egress_allowed_hosts: Set[str]
    providers: Dict[str, ProviderConfig]

    def provider(self, provider_id: str) -> Optional[ProviderConfig]:
        return self.providers.get(provider_id)

    def host_allowed(self, host: str) -> bool:
        normalized = host.strip().lower()
        return normalized in self.egress_allowed_hosts


def _parse_data_classes(raw: Any) -> Set[MedxDataClass]:
    if not isinstance(raw, list):
        return {MedxDataClass.SYNTHETIC}
    out: Set[MedxDataClass] = set()
    for item in raw:
        try:
            out.add(MedxDataClass(str(item).strip().upper()))
        except ValueError:
            continue
    return out or {MedxDataClass.SYNTHETIC}


def _parse_models(raw: Any) -> List[ModelPriceConfig]:
    if not isinstance(raw, list):
        return []
    models: List[ModelPriceConfig] = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        models.append(
            ModelPriceConfig(
                model_id=str(row.get("id") or row.get("model_id") or "").strip(),
                input_per_million_usd=float(row.get("input_per_million_usd") or 0.0),
                output_per_million_usd=float(row.get("output_per_million_usd") or 0.0),
                long_context_input_multiplier=float(row.get("long_context_input_multiplier") or 2.0),
                long_context_prompt_threshold=int(row.get("long_context_prompt_threshold") or 200_000),
                context_window_tokens=int(row.get("context_window_tokens") or 1_048_576),
                enabled=bool(row.get("enabled", False)),
                default=bool(row.get("default", False)),
                escalation=bool(row.get("escalation", False)),
                prices_verified_on=str(row.get("prices_verified_on") or ""),
            )
        )
    return [m for m in models if m.model_id]


def load_model_gateway_config(path: Optional[Path] = None) -> ModelGatewayConfig:
    cfg_path = path or Path(
        (os.environ.get("S3M_MEDX_MODEL_GATEWAY_CONFIG") or str(_DEFAULT_CONFIG)).strip()
    )
    if not cfg_path.is_file():
        return ModelGatewayConfig(egress_allowed_hosts=set(), providers={})

    raw: Dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    egress_hosts = {
        str(h).strip().lower()
        for h in (raw.get("egress_allowed_hosts") or [])
        if str(h).strip()
    }
    providers: Dict[str, ProviderConfig] = {}
    for row in raw.get("providers") or []:
        if not isinstance(row, dict):
            continue
        provider_id = str(row.get("id") or "").strip()
        if not provider_id:
            continue
        policy_raw = row.get("policy") or {}
        base_url = str(row.get("base_url") or "").strip().rstrip("/")
        host = base_url.split("://", 1)[-1].split("/", 1)[0].lower()
        if host:
            egress_hosts.add(host)
        providers[provider_id] = ProviderConfig(
            provider_id=provider_id,
            provider_type=str(row.get("type") or "openai_compatible"),
            base_url=base_url,
            enabled=bool(row.get("enabled", False)),
            api_key_env=str(row.get("api_key_env") or "MEDX_XAI_API_KEY"),
            policy=ProviderPolicyConfig(
                allowed_data_classes=_parse_data_classes(policy_raw.get("allowed_data_classes")),
                baa_executed=bool(policy_raw.get("baa_executed", False)),
                zero_data_retention=bool(policy_raw.get("zero_data_retention", False)),
            ),
            models=_parse_models(row.get("models")),
            supports_json_schema=bool(row.get("supports_json_schema", True)),
            connect_timeout_seconds=float(row.get("connect_timeout_seconds") or 10.0),
            read_timeout_seconds=float(row.get("read_timeout_seconds") or 120.0),
            max_retries=int(row.get("max_retries") or 2),
        )
    return ModelGatewayConfig(egress_allowed_hosts=egress_hosts, providers=providers)