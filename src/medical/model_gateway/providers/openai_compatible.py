"""Generic OpenAI-style /v1/chat/completions client — httpx only, no vendor SDKs."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

import httpx

from src.medical.model_gateway.config import ModelPriceConfig, ProviderConfig
from src.medical.model_gateway.egress import EgressClient
from src.medical.model_gateway.secrets import MedxSecretProvider
from src.medical.model_gateway.types import (
    ChatMessage,
    ProviderCompletionRequest,
    ProviderCompletionResult,
    ProviderHealth,
    TokenUsage,
)

logger = logging.getLogger("s3m.medical.model_gateway.openai_compatible")


class OpenAICompatibleProvider:
    """Shared chat-completions transport for OpenAI-compatible vendor APIs."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        egress: EgressClient,
        secrets: Optional[MedxSecretProvider] = None,
    ) -> None:
        self._config = config
        self._egress = egress
        self._secrets = secrets or MedxSecretProvider()

    @property
    def provider_id(self) -> str:
        return self._config.provider_id

    def health(self) -> ProviderHealth:
        if not self._config.enabled:
            return ProviderHealth(self.provider_id, False, "provider disabled in config")
        if not self._api_key():
            return ProviderHealth(self.provider_id, False, "api_key_missing")
        if not self._config.base_url:
            return ProviderHealth(self.provider_id, False, "base_url_missing")
        return ProviderHealth(self.provider_id, True, "ok")

    def complete(self, request: ProviderCompletionRequest) -> ProviderCompletionResult:
        model_cfg = self._config.model_by_id(request.model) or self._config.default_model()
        if model_cfg is None:
            return ProviderCompletionResult(
                provider_id=self.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason=f"unknown model {request.model!r}",
            )
        if not model_cfg.enabled:
            return ProviderCompletionResult(
                provider_id=self.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason="model_disabled",
            )

        api_key = self._api_key()
        if not api_key:
            return ProviderCompletionResult(
                provider_id=self.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason="api_key_missing",
            )

        payload = self._build_payload(request, model_cfg)
        url = f"{self._config.base_url}/chat/completions"
        timeout = httpx.Timeout(
            connect=self._config.connect_timeout_seconds,
            read=self._config.read_timeout_seconds,
            write=self._config.connect_timeout_seconds,
            pool=self._config.connect_timeout_seconds,
        )
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        response = self._egress.post_json(
            url=url,
            headers=headers,
            payload=payload,
            timeout=timeout,
            provider_id=self.provider_id,
            tenant_id=request.tenant_id,
            model=request.model,
            data_class=request.data_class.value,
            max_retries=self._config.max_retries,
        )
        if response.status_code >= 400:
            return ProviderCompletionResult(
                provider_id=self.provider_id,
                model=request.model,
                abstained=True,
                abstain_reason=f"http_{response.status_code}",
                raw_error=self._safe_error_text(response),
            )

        body = response.json()
        content = self._extract_content(body)
        usage = TokenUsage.from_openai_usage(body.get("usage"))
        if request.json_schema is not None:
            schema_err = self._validate_json_schema(content, request.json_schema)
            if schema_err:
                return ProviderCompletionResult(
                    provider_id=self.provider_id,
                    model=request.model,
                    content=content,
                    usage=usage,
                    abstained=True,
                    abstain_reason=schema_err,
                )

        cost = model_cfg.estimate_cost_usd(
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
        )
        return ProviderCompletionResult(
            provider_id=self.provider_id,
            model=request.model,
            content=content,
            usage=usage,
            estimated_cost_usd=cost,
        )

    def _api_key(self) -> Optional[str]:
        env_name = self._config.api_key_env
        if env_name.startswith("MEDX_"):
            return self._secrets.get(env_name)
        return self._secrets.get(env_name.removeprefix("MEDX_") if env_name else "XAI_API_KEY")

    def _build_payload(
        self,
        request: ProviderCompletionRequest,
        model_cfg: ModelPriceConfig,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": request.model or model_cfg.model_id,
            "messages": [m.to_api_dict() for m in request.messages],
            "temperature": float(request.temperature),
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = int(request.max_tokens)
        if request.json_schema and self._config.supports_json_schema:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": str(request.json_schema.get("name") or "medx_structured_output"),
                    "strict": bool(request.json_schema.get("strict", True)),
                    "schema": request.json_schema.get("schema") or request.json_schema,
                },
            }
        return payload

    @staticmethod
    def _extract_content(body: Dict[str, Any]) -> str:
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        message = choices[0].get("message") if isinstance(choices[0], dict) else {}
        if not isinstance(message, dict):
            return ""
        return str(message.get("content") or "")

    @staticmethod
    def _validate_json_schema(content: str, json_schema: Dict[str, Any]) -> Optional[str]:
        try:
            parsed = json.loads(content or "{}")
        except json.JSONDecodeError:
            return "structured_output_not_json"
        schema = json_schema.get("schema") if isinstance(json_schema.get("schema"), dict) else json_schema
        required = schema.get("required") if isinstance(schema, dict) else None
        if isinstance(required, list):
            missing = [key for key in required if key not in parsed]
            if missing:
                return f"structured_output_missing_fields:{','.join(missing)}"
        if isinstance(schema, dict) and schema.get("type") == "object" and not isinstance(parsed, dict):
            return "structured_output_not_object"
        return None

    @staticmethod
    def _safe_error_text(response: httpx.Response) -> str:
        try:
            text = (response.text or "")[:500]
        except Exception:
            text = ""
        return text