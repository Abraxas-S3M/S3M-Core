"""Shared types for MEDX external model providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class MedxDataClass(str, Enum):
    """Classification of payload sent to an external API — drives HIPAA egress policy."""

    SYNTHETIC = "SYNTHETIC"
    DE_IDENTIFIED = "DE_IDENTIFIED"
    PHI = "PHI"


@dataclass(frozen=True)
class ChatMessage:
    role: str
    content: str

    def to_api_dict(self) -> Dict[str, str]:
        role = (self.role or "user").strip().lower()
        if role not in {"system", "user", "assistant", "tool"}:
            role = "user"
        return {"role": role, "content": str(self.content or "")}


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_prompt_tokens: int = 0
    total_tokens: int = 0

    @staticmethod
    def from_openai_usage(raw: Optional[Dict[str, Any]]) -> "TokenUsage":
        if not isinstance(raw, dict):
            return TokenUsage()
        prompt = int(raw.get("prompt_tokens") or 0)
        completion = int(raw.get("completion_tokens") or 0)
        total = int(raw.get("total_tokens") or (prompt + completion))
        cached = 0
        details = raw.get("prompt_tokens_details")
        if isinstance(details, dict):
            cached = int(details.get("cached_tokens") or 0)
        return TokenUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            cached_prompt_tokens=cached,
            total_tokens=total,
        )


@dataclass(frozen=True)
class ProviderCompletionRequest:
    """Inbound completion request before policy and provider dispatch."""

    provider_id: str
    model: str
    messages: List[ChatMessage]
    data_class: MedxDataClass
    tenant_id: str = "synthetic-demo"
    json_schema: Optional[Dict[str, Any]] = None
    temperature: float = 0.0
    max_tokens: Optional[int] = None


@dataclass
class ProviderCompletionResult:
    """Provider outcome — abstain when policy or schema validation fails."""

    provider_id: str
    model: str
    content: str = ""
    usage: TokenUsage = field(default_factory=TokenUsage)
    estimated_cost_usd: float = 0.0
    abstained: bool = False
    abstain_reason: Optional[str] = None
    blocked_before_http: bool = False
    raw_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "model": self.model,
            "content": self.content,
            "usage": {
                "prompt_tokens": self.usage.prompt_tokens,
                "completion_tokens": self.usage.completion_tokens,
                "cached_prompt_tokens": self.usage.cached_prompt_tokens,
                "total_tokens": self.usage.total_tokens,
            },
            "estimated_cost_usd": self.estimated_cost_usd,
            "abstained": self.abstained,
            "abstain_reason": self.abstain_reason,
            "blocked_before_http": self.blocked_before_http,
        }


@dataclass(frozen=True)
class ProviderHealth:
    provider_id: str
    healthy: bool
    detail: str