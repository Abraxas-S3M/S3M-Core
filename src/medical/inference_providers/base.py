"""Base MEDX inference provider adapter contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional

from src.medical.inference_providers.models import ProviderEntry
from src.medical.inference_providers.transport import TransportFn


@dataclass(frozen=True)
class ChatCompletionRequest:
    prompt: str
    model: Optional[str] = None
    max_tokens: int = 512
    temperature: float = 0.0


@dataclass(frozen=True)
class ChatCompletionResult:
    text: str
    model: str
    provider_id: str
    raw: Dict[str, Any]
    usage: Dict[str, Any]


class MedxInferenceProviderAdapter(ABC):
    """Vendor adapter — network I/O only through injected transport (tests use RecordedTransport)."""

    def __init__(
        self,
        *,
        provider_id: str,
        entry: ProviderEntry,
        transport: TransportFn,
        api_key: str = "",
    ) -> None:
        self.provider_id = provider_id
        self.entry = entry
        self._transport = transport
        self._api_key = api_key

    @abstractmethod
    def complete(self, request: ChatCompletionRequest) -> ChatCompletionResult:
        ...