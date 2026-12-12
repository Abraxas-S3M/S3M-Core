"""Allowlisted HTTP egress for MEDX knowledge connectors."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import os

import httpx

logger = logging.getLogger("s3m.medical.knowledge.egress")


class KnowledgeEgressDeniedError(RuntimeError):
    """Raised when host is not listed in medx_knowledge_sources.yaml."""


class KnowledgeEgressClient:
    """GET/POST JSON against allowlisted public knowledge hosts only."""

    def __init__(
        self,
        allowed_hosts: frozenset[str],
        *,
        transport: Optional[httpx.BaseTransport] = None,
        timeout: float = 30.0,
    ) -> None:
        self._allowed_hosts = allowed_hosts
        self._transport = transport
        self._timeout = httpx.Timeout(timeout)

    def _assert_host_allowed(self, url: str) -> str:
        if self._transport is None and os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") != "1":
            # Real network only when live egress is switched on; injected test transports are unaffected.
            raise KnowledgeEgressDeniedError(
                "live knowledge egress is disabled (set S3M_MEDX_KNOWLEDGE_LIVE=1 to allow real calls)"
            )
        host = urlparse(url).hostname
        if not host:
            raise KnowledgeEgressDeniedError(f"invalid knowledge URL: {url!r}")
        normalized = host.lower()
        if normalized not in self._allowed_hosts:
            raise KnowledgeEgressDeniedError(
                f"egress host {normalized!r} not in medx_knowledge_sources.yaml allowlist"
            )
        from src.medical.deployment.residency import assert_host_residency_allowed

        assert_host_residency_allowed(normalized, category="knowledge")
        return normalized

    def get_text(self, url: str, *, params: Optional[Dict[str, Any]] = None) -> str:
        host = self._assert_host_allowed(url)
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            response = client.get(url, params=params or {})
            response.raise_for_status()
            logger.debug("knowledge egress GET host=%s status=%s", host, response.status_code)
            return response.text

    def get_json(self, url: str, *, params: Optional[Dict[str, Any]] = None) -> Any:
        host = self._assert_host_allowed(url)
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            response = client.get(url, params=params or {})
            response.raise_for_status()
            logger.debug("knowledge egress GET json host=%s status=%s", host, response.status_code)
            return response.json()

    def post_json(
        self,
        url: str,
        *,
        json_body: Any,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Any:
        host = self._assert_host_allowed(url)
        with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
            response = client.post(url, params=params or {}, json=json_body, headers=headers or {})
            response.raise_for_status()
            logger.debug("knowledge egress POST json host=%s status=%s", host, response.status_code)
            return response.json()
