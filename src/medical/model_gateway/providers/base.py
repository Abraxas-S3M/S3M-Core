"""Provider protocol — real vendors plug in later; gateway never calls the network in this phase."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Protocol

from src.medical.model_gateway.models import GatewayRequest, ProviderKind, TokenUsage


@dataclass(frozen=True)
class ProviderInvokeResult:
    """Normalized provider output before policy validation and audit."""

    content: str
    parsed: dict | None
    citations: List[str]
    usage: TokenUsage
    model_revision: str = ""
    latency_ms: int = 0
    error: str = ""


class Provider(Protocol):
    """One callable backend (internal engine or external API adapter)."""

    @property
    def provider_id(self) -> str: ...

    @property
    def kind(self) -> ProviderKind: ...

    def health(self) -> bool: ...

    def invoke(
        self,
        request: GatewayRequest,
        *,
        model_id: str,
        deadline_ms: int,
    ) -> ProviderInvokeResult: ...