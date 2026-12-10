"""Model gateway facade — policy before HTTP, provider dispatch, synthetic-first defaults."""

from __future__ import annotations

from typing import Dict, Optional

import httpx

from src.medical.model_gateway.audit import EgressAuditLog
from src.medical.model_gateway.config import ModelGatewayConfig, ProviderConfig, load_model_gateway_config
from src.medical.model_gateway.egress import EgressClient
from src.medical.model_gateway.policy import evaluate_provider_data_policy
from src.medical.model_gateway.providers.openai_compatible import OpenAICompatibleProvider
from src.medical.model_gateway.providers.xai import XaiProvider
from src.medical.model_gateway.types import ProviderCompletionRequest, ProviderCompletionResult, ProviderHealth


class ModelGateway:
    """Single entry for MEDX EXTERNAL_API providers."""

    def __init__(
        self,
        config: Optional[ModelGatewayConfig] = None,
        *,
        audit_log: Optional[EgressAuditLog] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self._config = config or load_model_gateway_config()
        self._audit = audit_log or EgressAuditLog()
        self._egress = EgressClient(self._config, audit_log=self._audit, transport=transport)
        self._providers = self._build_providers()

    @property
    def egress_audit(self) -> EgressAuditLog:
        return self._audit

    def _build_providers(self) -> Dict[str, OpenAICompatibleProvider]:
        built: Dict[str, OpenAICompatibleProvider] = {}
        for provider_id, cfg in self._config.providers.items():
            built[provider_id] = self._instantiate_provider(cfg)
        return built

    def _instantiate_provider(self, cfg: ProviderConfig) -> OpenAICompatibleProvider:
        if cfg.provider_type == "xai":
            return XaiProvider(cfg, egress=self._egress)
        return OpenAICompatibleProvider(cfg, egress=self._egress)

    def complete(self, request: ProviderCompletionRequest) -> ProviderCompletionResult:
        provider = self._providers.get(request.provider_id)
        if provider is None:
            return ProviderCompletionResult(
                provider_id=request.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason="unknown_provider",
                blocked_before_http=True,
            )

        cfg = self._config.provider(request.provider_id)
        if cfg is None:
            return ProviderCompletionResult(
                provider_id=request.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason="provider_config_missing",
                blocked_before_http=True,
            )

        denial = evaluate_provider_data_policy(cfg.policy, request.data_class)
        if denial:
            return ProviderCompletionResult(
                provider_id=request.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason=denial,
                blocked_before_http=True,
            )

        if not cfg.enabled:
            return ProviderCompletionResult(
                provider_id=request.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason="provider_disabled",
                blocked_before_http=True,
            )

        health = provider.health()
        if not health.healthy:
            return ProviderCompletionResult(
                provider_id=request.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason=health.detail,
                blocked_before_http=True,
            )

        model_cfg = cfg.model_by_id(request.model)
        if model_cfg and not model_cfg.enabled:
            return ProviderCompletionResult(
                provider_id=request.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason="model_disabled",
                blocked_before_http=True,
            )

        return provider.complete(request)

    def provider_health(self, provider_id: str) -> ProviderHealth:
        provider = self._providers.get(provider_id)
        if provider is None:
            return ProviderHealth(provider_id, False, "unknown_provider")
        return provider.health()