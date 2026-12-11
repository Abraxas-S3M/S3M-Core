"""OpenAI-compatible chat/completions adapter (OpenAI, Mistral, Azure Foundry) for recorded transports."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from src.medical.inference_providers.base import (
    ChatCompletionRequest,
    ChatCompletionResult,
    MedxInferenceProviderAdapter,
)
from src.medical.inference_providers.transport import HttpRequest


def _with_api_version(url: str, api_version: str | None) -> str:
    if not api_version:
        return url
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["api-version"] = api_version
    return urlunparse(parsed._replace(query=urlencode(query)))


class OpenAICompatibleChatProvider(MedxInferenceProviderAdapter):
    """Thin wrapper over /v1/chat/completions with optional Azure api-version query param."""

    def complete(self, request: ChatCompletionRequest) -> ChatCompletionResult:
        conn = self.entry.connection
        base = str(conn.get("base_url") or "").rstrip("/")
        if not base:
            raise ValueError("openai_compatible connection.base_url required")

        model = request.model or str(conn.get("default_model") or conn.get("deployment_name") or "")
        if not model:
            raise ValueError("model or connection.default_model required")

        path = "/chat/completions"
        if conn.get("deployment_name") and "azure" in base.lower():
            deployment = str(conn["deployment_name"])
            path = f"/openai/deployments/{deployment}/chat/completions"

        url = _with_api_version(f"{base}{path}", conn.get("api_version"))
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": request.prompt}],
            "max_tokens": int(request.max_tokens),
            "temperature": float(request.temperature),
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        body = json.dumps(payload).encode("utf-8")
        response = self._transport(HttpRequest(method="POST", url=url, headers=headers, body=body))
        if response.status >= 400:
            raise RuntimeError(f"openai_compatible_http_{response.status}")

        data = response.json()
        choices = data.get("choices") or []
        message = (choices[0] or {}).get("message") or {}
        text = str(message.get("content") or "")
        return ChatCompletionResult(
            text=text,
            model=str(data.get("model") or model),
            provider_id=self.provider_id,
            raw=data,
            usage=dict(data.get("usage") or {}),
        )
