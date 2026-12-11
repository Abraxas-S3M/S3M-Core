"""Google Vertex AI Gemini adapter (non-OpenAI generateContent API)."""

from __future__ import annotations

import json
from typing import Any

from src.medical.inference_providers.base import (
    ChatCompletionRequest,
    ChatCompletionResult,
    MedxInferenceProviderAdapter,
)
from src.medical.inference_providers.transport import HttpRequest


class VertexGeminiProvider(MedxInferenceProviderAdapter):
    """Calls publishers/google/models/{model}:generateContent on Vertex AI."""

    def complete(self, request: ChatCompletionRequest) -> ChatCompletionResult:
        conn = self.entry.connection
        project_id = str(conn.get("project_id") or "").strip()
        region = str(conn.get("region") or "").strip()
        model_id = request.model or str(conn.get("model_id") or "")
        if not project_id or not region or not model_id:
            raise ValueError("vertex connection requires project_id, region, and model_id")

        url = (
            f"https://{region}-aiplatform.googleapis.com/v1/"
            f"projects/{project_id}/locations/{region}/publishers/google/models/{model_id}:generateContent"
        )
        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": request.prompt}]}],
            "generationConfig": {
                "maxOutputTokens": int(request.max_tokens),
                "temperature": float(request.temperature),
            },
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        body = json.dumps(payload).encode("utf-8")
        response = self._transport(HttpRequest(method="POST", url=url, headers=headers, body=body))
        if response.status >= 400:
            raise RuntimeError(f"vertex_http_{response.status}")

        data = response.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
        text = str((parts[0] or {}).get("text") or "")
        usage = dict(data.get("usageMetadata") or {})
        return ChatCompletionResult(
            text=text,
            model=model_id,
            provider_id=self.provider_id,
            raw=data,
            usage=usage,
        )
