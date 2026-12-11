"""Deprecated shim — resolves adapters from the unified model gateway catalog."""

from __future__ import annotations

import os
import warnings
from typing import Mapping, Optional

from src.medical.inference_providers.base import MedxInferenceProviderAdapter
from src.medical.inference_providers.catalog import MedxProviderCatalog, load_provider_catalog
from src.medical.inference_providers.errors import (
    MedxProviderDataClassDenied,
    MedxProviderDenylisted,
    MedxProviderDisabled,
)
from src.medical.inference_providers.models import ProviderEntry
from src.medical.inference_providers.transport import TransportFn


def _resolve_api_key(entry: ProviderEntry, environ: Mapping[str, str]) -> str:
    auth_env = str(entry.connection.get("auth_env") or "").strip()
    if not auth_env:
        return ""
    return environ.get(auth_env, environ.get(f"S3M_{auth_env}", ""))


class MedxInferenceProviderRegistry:
    """Config-driven factory for MEDX LLM vendor adapters (gateway-backed)."""

    def __init__(
        self,
        catalog: Optional[MedxProviderCatalog] = None,
        *,
        transport: Optional[TransportFn] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        warnings.warn(
            "MedxInferenceProviderRegistry is deprecated; use MedxModelGateway",
            DeprecationWarning,
            stacklevel=2,
        )
        self._catalog = catalog or load_provider_catalog()
        self._transport = transport
        self._environ = dict(environ or os.environ)

    @property
    def catalog(self) -> MedxProviderCatalog:
        return self._catalog

    def get_entry(self, provider_id: str) -> ProviderEntry:
        entry = self._catalog.get(provider_id)
        if entry is None:
            raise KeyError(provider_id)
        return entry

    def assert_invocable(self, provider_id: str, *, data_class: str = "SYNTHETIC") -> ProviderEntry:
        entry = self.get_entry(provider_id)
        if entry.denylisted:
            raise MedxProviderDenylisted(provider_id, str(entry.denylist_reason or ""))
        if not entry.enabled:
            raise MedxProviderDisabled(provider_id)
        allowed = tuple(entry.allowed_data_classes)
        if data_class not in allowed:
            raise MedxProviderDataClassDenied(provider_id, data_class, allowed)
        return entry

    def build_adapter(self, provider_id: str) -> MedxInferenceProviderAdapter:
        entry = self.assert_invocable(provider_id)
        transport = self._transport
        if transport is None:
            raise RuntimeError("HTTP transport not configured for MEDX inference provider")

        api_key = _resolve_api_key(entry, self._environ)
        adapter = entry.adapter
        if adapter == "openai_compatible":
            from src.medical.model_gateway.providers.openai_compatible_chat import OpenAICompatibleChatProvider

            return OpenAICompatibleChatProvider(
                provider_id=provider_id,
                entry=entry,
                transport=transport,
                api_key=api_key,
            )
        if adapter == "vertex":
            from src.medical.model_gateway.providers.vertex_gemini import VertexGeminiProvider

            return VertexGeminiProvider(
                provider_id=provider_id,
                entry=entry,
                transport=transport,
                api_key=api_key,
            )
        if adapter == "anthropic":
            from src.medical.model_gateway.providers.anthropic_messages import AnthropicMessagesProvider

            return AnthropicMessagesProvider(
                provider_id=provider_id,
                entry=entry,
                transport=transport,
                api_key=api_key,
            )
        if adapter == "mg02":
            from src.medical.model_gateway.providers.vllm_mg02_chat import Mg02VllmChatProvider

            return Mg02VllmChatProvider(
                provider_id=provider_id,
                entry=entry,
                transport=transport,
                api_key=api_key,
            )
        raise RuntimeError(f"unsupported adapter {adapter!r} for provider {provider_id!r}")
