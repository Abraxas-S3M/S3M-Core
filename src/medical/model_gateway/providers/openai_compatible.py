"""Generic OpenAI-style /v1/chat/completions client — httpx only, no vendor SDKs."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from src.medical.model_gateway.egress import EgressClient
from src.medical.model_gateway.models import GatewayRequest, ProviderKind, TokenUsage
from src.medical.model_gateway.policy import ProviderConfig
from src.medical.model_gateway.providers.base import ProviderInvokeResult
from src.medical.model_gateway.secrets import MedxSecretProvider

logger = logging.getLogger("s3m.medical.model_gateway.openai_compatible")


@dataclass
class OpenAICompatibleProvider:
    """Shared chat-completions transport for OpenAI-compatible vendor APIs."""

    provider_cfg: ProviderConfig
    egress: EgressClient
    secrets: MedxSecretProvider = field(default_factory=MedxSecretProvider)

    @property
    def provider_id(self) -> str:
        return self.provider_cfg.provider_id

    @property
    def kind(self) -> ProviderKind:
        return self.provider_cfg.kind

    def health(self) -> bool:
        return self._api_key() is not None and bool(self.provider_cfg.base_url)

    def invoke(
        self,
        request: GatewayRequest,
        *,
        model_id: str,
        deadline_ms: int,
    ) -> ProviderInvokeResult:
        api_key = self._api_key()
        if not api_key:
            return ProviderInvokeResult(content="", parsed=None, citations=[], usage=TokenUsage(), error="api_key_missing")

        payload = self._build_payload(request, model_id)
        url = f"{self.provider_cfg.base_url.rstrip('/')}/chat/completions"
        timeout = httpx.Timeout(
            connect=min(self.provider_cfg.connect_timeout_seconds, max(deadline_ms / 1000.0, 0.1)),
            read=min(self.provider_cfg.read_timeout_seconds, max(deadline_ms / 1000.0, 0.1)),
            write=self.provider_cfg.connect_timeout_seconds,
            pool=self.provider_cfg.connect_timeout_seconds,
        )
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        try:
            response = self.egress.post_json(
                url=url,
                headers=headers,
                payload=payload,
                timeout=timeout,
                provider_id=self.provider_id,
                tenant_id=request.tenant_id,
                model=model_id,
                data_class=request.data_classification.value,
                max_retries=self.provider_cfg.max_retries,
            )
        except httpx.TimeoutException:
            return ProviderInvokeResult(content="", parsed=None, citations=[], usage=TokenUsage(), error="deadline_exceeded")
        except Exception as exc:
            logger.warning("openai_compatible invoke failed provider=%s err=%s", self.provider_id, type(exc).__name__)
            return ProviderInvokeResult(content="", parsed=None, citations=[], usage=TokenUsage(), error="egress_error")

        if response.status_code >= 400:
            return ProviderInvokeResult(
                content="",
                parsed=None,
                citations=[],
                usage=TokenUsage(),
                error=f"http_{response.status_code}",
            )

        body = response.json()
        content = self._extract_content(body)
        usage = self._parse_usage(body.get("usage"))
        parsed: Optional[Dict[str, Any]] = None
        if content:
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                parsed = None
        return ProviderInvokeResult(
            content=content,
            parsed=parsed,
            citations=list(request.evidence_refs[:1]),
            usage=usage,
            model_revision=str(body.get("system_fingerprint") or ""),
        )

    def _api_key(self) -> Optional[str]:
        env_name = (self.provider_cfg.api_key_env or "MEDX_XAI_API_KEY").strip()
        if env_name.startswith("MEDX_"):
            return self.secrets.get(env_name)
        return self.secrets.get(f"MEDX_{env_name}")

    def _build_payload(self, request: GatewayRequest, model_id: str) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": model_id,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": float(request.temperature),
            "max_tokens": int(request.max_output_tokens),
        }
        if request.response_schema is not None and self.provider_cfg.supports_json_schema:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "medx_structured_output",
                    "strict": True,
                    "schema": request.response_schema,
                },
            }
        return self._sanitize_payload(payload)

    def _sanitize_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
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
    def _parse_usage(raw: Any) -> TokenUsage:
        if not isinstance(raw, dict):
            return TokenUsage()
        prompt = int(raw.get("prompt_tokens") or 0)
        completion = int(raw.get("completion_tokens") or 0)
        cached = 0
        details = raw.get("prompt_tokens_details")
        if isinstance(details, dict):
            cached = int(details.get("cached_tokens") or 0)
        return TokenUsage(input_tokens=prompt, output_tokens=completion, cached_input_tokens=cached)