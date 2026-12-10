"""xAI Grok provider — synthetic-only defaults until BAA and ZDR contracts are executed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict

from src.medical.model_gateway.providers.openai_compatible import OpenAICompatibleProvider


@dataclass
class XaiProvider(OpenAICompatibleProvider):
    """
    xAI chat completions for MEDX.

    Server-side tools (web / X search) are never enabled — they add cost and pull unvetted
    content into clinical drafts.
    """

    def _sanitize_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        cleaned = super()._sanitize_payload(payload)
        for forbidden in ("tools", "tool_choice", "search_parameters", "web_search"):
            cleaned.pop(forbidden, None)
        return cleaned