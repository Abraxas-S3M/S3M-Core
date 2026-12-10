"""xAI Grok provider — synthetic-only defaults until BAA and ZDR contracts are executed."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.model_gateway.egress import EgressClient
from src.medical.model_gateway.providers.openai_compatible import OpenAICompatibleProvider
from src.medical.model_gateway.secrets import MedxSecretProvider
from src.medical.model_gateway.types import ProviderCompletionRequest


class XaiProvider(OpenAICompatibleProvider):
    """
    xAI chat completions for MEDX.

    Server-side tools (web / X search) are never enabled — they add cost and pull unvetted
    content into clinical drafts.
    """

    def __init__(
        self,
        config,
        *,
        egress: EgressClient,
        secrets: MedxSecretProvider | None = None,
    ) -> None:
        super().__init__(config, egress=egress, secrets=secrets)

    def complete(self, request: ProviderCompletionRequest):
        sanitized = ProviderCompletionRequest(
            provider_id=request.provider_id,
            model=request.model,
            messages=request.messages,
            data_class=request.data_class,
            tenant_id=request.tenant_id,
            json_schema=request.json_schema,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )
        return super().complete(sanitized)

    def _build_payload(self, request: ProviderCompletionRequest, model_cfg) -> Dict[str, Any]:
        payload = super()._build_payload(request, model_cfg)
        # Explicitly omit xAI server-side search/tools — clinical boundary must stay offline-vetted.
        for forbidden in ("tools", "tool_choice", "search_parameters", "web_search"):
            payload.pop(forbidden, None)
        return payload