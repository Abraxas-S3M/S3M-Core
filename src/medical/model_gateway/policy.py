"""Egress policy for MEDX model gateway — fail closed on missing config or ambiguous residency."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import yaml

from src.medical.model_gateway.models import DataClassification, GatewayRequest, ProviderKind

_DEFAULT_CONFIG = Path("configs/medical/medx_model_gateway.yaml")


@dataclass(frozen=True)
class ModelPricing:
    model_id: str
    input_usd_per_mtok: Decimal
    cached_input_usd_per_mtok: Decimal
    output_usd_per_mtok: Decimal
    context_window: int
    prices_verified_on: str
    long_context_prompt_threshold: int = 200_000
    long_context_input_multiplier: Decimal = Decimal("2")
    escalation: bool = False


@dataclass(frozen=True)
class ProviderConfig:
    provider_id: str
    kind: ProviderKind
    vendor: str
    base_url: str
    models: Dict[str, ModelPricing]
    allowed_data_classes: frozenset[DataClassification]
    baa_executed: bool
    zero_data_retention: bool
    data_residency: frozenset[str]
    enabled: bool
    denylisted: bool
    denylist_reason: str
    default_model: str = ""
    api_key_env: str = ""
    max_retries: int = 2
    connect_timeout_seconds: float = 10.0
    read_timeout_seconds: float = 120.0
    supports_json_schema: bool = True
    adapter: str = ""
    catalog_id: str = ""
    connection: Dict[str, Any] = field(default_factory=dict)

    def default_model_id(self) -> Optional[str]:
        if not self.models:
            return None
        if self.default_model and self.default_model in self.models:
            return self.default_model
        for mid, pricing in self.models.items():
            if not pricing.escalation:
                return mid
        return sorted(self.models.keys())[0]


@dataclass(frozen=True)
class TenantBudgetCaps:
    daily_usd_cap: Decimal
    monthly_usd_cap: Decimal


@dataclass(frozen=True)
class TenantConfig:
    tenant_id: str
    data_residency: frozenset[str]
    allowed_providers: frozenset[str]


@dataclass
class EgressPolicy:
    """Loaded YAML policy with rule helpers — each public rule has a dedicated unit test."""

    policy_version: str
    providers: Dict[str, ProviderConfig]
    tenants: Dict[str, TenantConfig]
    default_budget: TenantBudgetCaps
    tenant_budgets: Dict[str, TenantBudgetCaps]
    egress_allowed_hosts: frozenset[str] = frozenset()

    def host_allowed(self, host: str) -> bool:
        normalized = str(host or "").strip().lower()
        return bool(normalized) and normalized in self.egress_allowed_hosts

    def get_tenant(self, tenant_id: str) -> TenantConfig:
        return self.tenants.get(
            tenant_id,
            TenantConfig(tenant_id=tenant_id, data_residency=frozenset(), allowed_providers=frozenset()),
        )

    def get_budget_caps(self, tenant_id: str) -> TenantBudgetCaps:
        return self.tenant_budgets.get(tenant_id, self.default_budget)

    def provider_allowed_for_data_class(
        self,
        provider: ProviderConfig,
        request: GatewayRequest,
        tenant: TenantConfig,
    ) -> Optional[str]:
        """Return denial reason or None if provider may carry this request."""
        if provider.denylisted:
            return provider.denylist_reason or "provider_denylisted"
        if not provider.enabled:
            return "provider_disabled"
        if request.data_classification not in provider.allowed_data_classes:
            return "data_class_not_allowed_on_provider"

        dc = request.data_classification
        if dc in {DataClassification.PHI, DataClassification.LIMITED_DATASET}:
            if provider.kind == ProviderKind.INTERNAL_S3M:
                return None
            if provider.kind == ProviderKind.EXTERNAL_API:
                if not (provider.baa_executed and provider.zero_data_retention):
                    return "external_phi_requires_baa_and_zdr"
                if not tenant.data_residency:
                    return "tenant_residency_unknown"
                if not tenant.data_residency <= provider.data_residency:
                    return "tenant_residency_not_subset_of_provider"
                return None
            return "unsupported_provider_kind"

        if dc == DataClassification.DEIDENTIFIED:
            if provider.kind == ProviderKind.INTERNAL_S3M:
                return None
            if provider.kind == ProviderKind.EXTERNAL_API:
                if not str(request.deidentification_attestation_id or "").strip():
                    return "missing_deidentification_attestation"
                return None
            return "unsupported_provider_kind"

        if dc == DataClassification.SYNTHETIC:
            return None

        return "unknown_data_classification"

    def tenant_may_use_provider(self, provider: ProviderConfig, tenant: TenantConfig) -> Optional[str]:
        """Default tenant posture: internal engines only until explicit provider opt-in."""
        if provider.kind == ProviderKind.INTERNAL_S3M:
            return None
        if provider.provider_id in tenant.allowed_providers:
            return None
        return "tenant_provider_not_allowlisted"

    def list_routing_candidates(
        self,
        request: GatewayRequest,
    ) -> List[tuple[ProviderConfig, str, Optional[str]]]:
        """Ordered candidates: (provider, model_id, denial_reason). MG-05: first allowed wins at invoke time."""
        preferred = str(request.preferred_engine_id or "").strip()
        if preferred:
            return self._routing_candidates_for_engine(request, preferred)
        tenant = self.get_tenant(request.tenant_id)
        candidates: List[tuple[ProviderConfig, str, Optional[str]]] = []
        for provider_id in sorted(self.providers.keys()):
            provider = self.providers[provider_id]
            model_id = provider.default_model_id() or ""
            reason = self.provider_allowed_for_data_class(provider, request, tenant)
            if reason is None:
                reason = self.tenant_may_use_provider(provider, tenant)
            candidates.append((provider, model_id, reason))
        return candidates

    def _routing_candidates_for_engine(
        self,
        request: GatewayRequest,
        engine_id: str,
    ) -> List[tuple[ProviderConfig, str, Optional[str]]]:
        tenant = self.get_tenant(request.tenant_id)
        for provider_id in sorted(self.providers.keys()):
            provider = self.providers[provider_id]
            if engine_id not in provider.models:
                continue
            reason = self.provider_allowed_for_data_class(provider, request, tenant)
            if reason is None:
                reason = self.tenant_may_use_provider(provider, tenant)
            return [(provider, engine_id, reason)]
        return []


def _parse_decimal(raw: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(raw if raw is not None else default))
    except Exception:
        return Decimal(default)


def _parse_data_classes(raw: Any) -> frozenset[DataClassification]:
    if not raw:
        return frozenset()
    out: set[DataClassification] = set()
    for item in raw:
        out.add(DataClassification(str(item).strip().upper()))
    return frozenset(out)


def _parse_provider(provider_id: str, raw: Mapping[str, Any]) -> ProviderConfig:
    models_raw = raw.get("models") or {}
    models: Dict[str, ModelPricing] = {}
    if isinstance(models_raw, dict):
        for mid, mdoc in models_raw.items():
            if not isinstance(mdoc, dict):
                continue
            models[str(mid)] = ModelPricing(
                model_id=str(mid),
                input_usd_per_mtok=_parse_decimal(mdoc.get("input_usd_per_mtok")),
                cached_input_usd_per_mtok=_parse_decimal(mdoc.get("cached_input_usd_per_mtok")),
                output_usd_per_mtok=_parse_decimal(mdoc.get("output_usd_per_mtok")),
                context_window=int(mdoc.get("context_window") or 0),
                prices_verified_on=str(mdoc.get("prices_verified_on") or ""),
                long_context_prompt_threshold=int(mdoc.get("long_context_prompt_threshold") or 200_000),
                long_context_input_multiplier=_parse_decimal(mdoc.get("long_context_input_multiplier"), "2"),
                escalation=bool(mdoc.get("escalation", False)),
            )
    kind_raw = str(raw.get("kind") or "INTERNAL_S3M").upper()
    kind = ProviderKind.INTERNAL_S3M if kind_raw == "INTERNAL_S3M" else ProviderKind.EXTERNAL_API
    residency = frozenset(str(c).upper() for c in (raw.get("data_residency") or []) if c)
    return ProviderConfig(
        provider_id=provider_id,
        kind=kind,
        vendor=str(raw.get("vendor") or ""),
        base_url=str(raw.get("base_url") or ""),
        models=models,
        allowed_data_classes=_parse_data_classes(raw.get("allowed_data_classes")),
        baa_executed=bool(raw.get("baa_executed")),
        zero_data_retention=bool(raw.get("zero_data_retention")),
        data_residency=residency,
        enabled=bool(raw.get("enabled", False)),
        denylisted=bool(raw.get("denylisted")),
        denylist_reason=str(raw.get("denylist_reason") or ""),
        default_model=str(raw.get("default_model") or ""),
        api_key_env=str(raw.get("api_key_env") or ""),
        max_retries=int(raw.get("max_retries") or 2),
        connect_timeout_seconds=float(raw.get("connect_timeout_seconds") or 10.0),
        read_timeout_seconds=float(raw.get("read_timeout_seconds") or 120.0),
        supports_json_schema=bool(raw.get("supports_json_schema", True)),
        adapter=str(raw.get("adapter") or ""),
        catalog_id=str(raw.get("catalog_id") or ""),
        connection=dict(raw.get("connection") or {}) if isinstance(raw.get("connection"), dict) else {},
    )


def _parse_budget(raw: Mapping[str, Any]) -> TenantBudgetCaps:
    return TenantBudgetCaps(
        daily_usd_cap=_parse_decimal(raw.get("daily_usd_cap"), "0"),
        monthly_usd_cap=_parse_decimal(raw.get("monthly_usd_cap"), "0"),
    )


def load_egress_policy(path: Optional[Path] = None) -> EgressPolicy:
    cfg_path = path or Path((os.environ.get("S3M_MEDX_MODEL_GATEWAY_CONFIG") or str(_DEFAULT_CONFIG)).strip())
    if not cfg_path.is_file():
        return EgressPolicy(
            policy_version="medx.model_gateway.v0",
            providers={},
            tenants={},
            default_budget=TenantBudgetCaps(daily_usd_cap=Decimal("0"), monthly_usd_cap=Decimal("0")),
            tenant_budgets={},
            egress_allowed_hosts=frozenset(),
        )
    doc: Dict[str, Any] = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    from src.medical.model_gateway.catalog import assert_no_duplicate_provider_ids_across_files

    assert_no_duplicate_provider_ids_across_files(gateway_doc=doc)
    hosts = {str(h).strip().lower() for h in (doc.get("egress_allowed_hosts") or []) if str(h).strip()}
    providers: Dict[str, ProviderConfig] = {}
    for pid, pdata in (doc.get("providers") or {}).items():
        if isinstance(pdata, dict):
            providers[str(pid)] = _parse_provider(str(pid), pdata)
            base_url = str(pdata.get("base_url") or "")
            if "://" in base_url:
                host = base_url.split("://", 1)[-1].split("/", 1)[0].lower()
                if host:
                    hosts.add(host)
    tenants: Dict[str, TenantConfig] = {}
    for tid, tdata in (doc.get("tenants") or {}).items():
        if not isinstance(tdata, dict):
            continue
        tenants[str(tid)] = TenantConfig(
            tenant_id=str(tid),
            data_residency=frozenset(str(c).upper() for c in (tdata.get("data_residency") or []) if c),
            allowed_providers=frozenset(str(p) for p in (tdata.get("allowed_providers") or []) if p),
        )
    budgets = doc.get("budgets") or {}
    default_budget = _parse_budget(budgets.get("default") or {})
    tenant_budgets: Dict[str, TenantBudgetCaps] = {}
    for tid, bdoc in (budgets.get("tenants") or {}).items():
        if isinstance(bdoc, dict):
            tenant_budgets[str(tid)] = _parse_budget(bdoc)
    return EgressPolicy(
        policy_version=str(doc.get("policy_version") or "medx.model_gateway.v1"),
        providers=providers,
        tenants=tenants,
        default_budget=default_budget,
        tenant_budgets=tenant_budgets,
        egress_allowed_hosts=frozenset(hosts),
    )


def estimate_cost_usd(pricing: ModelPricing, usage: Any) -> Decimal:
    """Per-request USD estimate from list prices — mission accounting, not vendor billing."""
    inp = Decimal(int(getattr(usage, "input_tokens", 0) or 0))
    cached = Decimal(int(getattr(usage, "cached_input_tokens", 0) or 0))
    out = Decimal(int(getattr(usage, "output_tokens", 0) or 0))
    billable_input = max(Decimal("0"), inp - cached)
    multiplier = (
        pricing.long_context_input_multiplier
        if inp >= Decimal(pricing.long_context_prompt_threshold)
        else Decimal("1")
    )
    mtok = Decimal("1000000")
    return (
        (billable_input / mtok) * pricing.input_usd_per_mtok * multiplier
        + (cached / mtok) * pricing.cached_input_usd_per_mtok
        + (out / mtok) * pricing.output_usd_per_mtok
    )
