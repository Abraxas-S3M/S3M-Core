"""Terminology egress wrapper — optional auth headers without widening global knowledge API."""

from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from src.medical.knowledge.egress import KnowledgeEgressClient


class TerminologyEgressClient:
    def __init__(self, inner: KnowledgeEgressClient) -> None:
        self._inner = inner

    def get_json(
        self,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        if not headers:
            return self._inner.get_json(url, params=params)
        self._inner._assert_host_allowed(url)  # noqa: SLF001 — shared allowlist enforcement
        with httpx.Client(transport=self._inner._transport, timeout=self._inner._timeout) as client:  # noqa: SLF001
            response = client.get(url, params=params or {}, headers=headers)
            response.raise_for_status()
            return response.json()

    def post_form(self, url: str, *, data: Dict[str, str]) -> Any:
        self._inner._assert_host_allowed(url)  # noqa: SLF001
        with httpx.Client(transport=self._inner._transport, timeout=self._inner._timeout) as client:  # noqa: SLF001
            response = client.post(url, data=data)
            response.raise_for_status()
            return response.json()
