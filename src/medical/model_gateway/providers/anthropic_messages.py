"""Anthropic Messages API adapter (Claude Haiku tier) — recorded-transport path."""

from __future__ import annotations

import json
from typing import Any

from src.medical.inference_providers.base import (
    ChatCompletionRequest,
    ChatCompletionResult,
    MedxInferenceProviderAdapter,
)
from src.medical.inference_providers.transport import HttpRequest


class AnthropicMessagesProvider(MedxInferenceProviderAdapter):
    """Thin wrapper over /v1/messages — not OpenAI-compatible."""

    def complete(self, request: ChatCompletionRequest) -> ChatCompletionResult:
        conn = self.entry.connection
        base = str(conn.get("base_url") or "https://api.anthropic.com").rstrip("/")
        model = request.model or str(conn.get("default_model") or "")
        api_version = str(conn.get("api_version") or "2023-06-01")
        if not model:
            raise ValueError("anthropic model or connection.default_model required")

        url = f"{base}/v1/messages"
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": int(request.max_tokens),
            "temperature": float(request.temperature),
            "messages": [{"role": "user", "content": request.prompt}],
        }
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": api_version,
        }
        if self._api_key:
            headers["x-api-key"] = self._api_key

        body = json.dumps(payload).encode("utf-8")
        response = self._transport(HttpRequest(method="POST", url=url, headers=headers, body=body))
        if response.status >= 400:
            raise RuntimeError(f"anthropic_http_{response.status}")

        data = response.json()
        blocks = data.get("content") or []
        text_parts = [str(b.get("text") or "") for b in blocks if b.get("type") == "text"]
        text = "".join(text_parts)
        usage = dict(data.get("usage") or {})
        return ChatCompletionResult(
            text=text,
            model=str(data.get("model") or model),
            provider_id=self.provider_id,
            raw=data,
            usage=usage,
        )
