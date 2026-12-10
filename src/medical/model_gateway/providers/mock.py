"""Deterministic mock provider for gateway contract tests — no network."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.model_gateway.models import GatewayRequest, ProviderKind, TokenUsage
from src.medical.model_gateway.providers.base import ProviderInvokeResult


@dataclass
class MockProvider:
    """Configurable stand-in for INTERNAL_S3M or EXTERNAL_API during policy and audit tests."""

    provider_id: str
    kind: ProviderKind = ProviderKind.INTERNAL_S3M
    latency_ms: int = 0
    fail_with: str = ""
    timeout_simulation: bool = False
    content_template: str = '{"summary":"synthetic gateway output"}'
    citations: List[str] = field(default_factory=list)
    model_revision: str = "mock-rev-1"
    usage: TokenUsage = field(default_factory=lambda: TokenUsage(input_tokens=10, output_tokens=5))

    def health(self) -> bool:
        return True

    def invoke(
        self,
        request: GatewayRequest,
        *,
        model_id: str,
        deadline_ms: int,
    ) -> ProviderInvokeResult:
        if self.timeout_simulation:
            time.sleep(max(deadline_ms, 50) / 1000.0 * 1.1)
            return ProviderInvokeResult(content="", citations=[], usage=TokenUsage(), error="deadline_exceeded")
        if self.latency_ms > 0:
            time.sleep(self.latency_ms / 1000.0)
        if self.fail_with:
            return ProviderInvokeResult(
                content="",
                citations=[],
                usage=TokenUsage(),
                error=self.fail_with,
            )
        content = self.content_template
        parsed: Optional[Dict[str, Any]] = None
        if request.response_schema:
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                parsed = None
        else:
            parsed = None
        cites = list(self.citations) if self.citations else list(request.evidence_refs[:1])
        return ProviderInvokeResult(
            content=content,
            parsed=parsed,
            citations=cites,
            usage=self.usage,
            model_revision=self.model_revision,
            latency_ms=self.latency_ms,
        )