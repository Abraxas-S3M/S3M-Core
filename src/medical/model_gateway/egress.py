"""Single egress path for MEDX external model APIs — host allowlist and redacted errors."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

import httpx

from src.medical.model_gateway.audit import EgressAuditEvent, EgressAuditLog

logger = logging.getLogger("s3m.medical.model_gateway.egress")


class EgressDeniedError(RuntimeError):
    """Raised when destination host is not listed in medx_model_gateway.yaml."""


class EgressClient:
    """Wraps httpx for outbound provider calls with allowlist enforcement."""

    def __init__(
        self,
        allowed_hosts: frozenset[str],
        *,
        audit_log: Optional[EgressAuditLog] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self._allowed_hosts = allowed_hosts
        self._audit = audit_log or EgressAuditLog()
        self._transport = transport

    @property
    def audit_log(self) -> EgressAuditLog:
        return self._audit

    def _assert_host_allowed(self, url: str) -> str:
        host = urlparse(url).hostname
        if not host:
            raise EgressDeniedError(f"invalid egress URL: {url!r}")
        normalized = host.lower()
        if normalized not in self._allowed_hosts:
            raise EgressDeniedError(
                f"egress host {normalized!r} not in medx_model_gateway.yaml allowlist"
            )
        from src.medical.deployment.residency import assert_host_residency_allowed

        assert_host_residency_allowed(normalized, category="model_providers")
        return normalized

    def post_json(
        self,
        *,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        timeout: httpx.Timeout,
        provider_id: str,
        tenant_id: str,
        model: str,
        data_class: str,
        max_retries: int = 2,
        should_retry: Optional[Callable[[int], bool]] = None,
    ) -> httpx.Response:
        """POST JSON with retries on 429/5xx; error logs omit request bodies."""
        host = self._assert_host_allowed(url)
        retry_predicate = should_retry or (lambda status: status == 429 or status >= 500)
        attempts = max(0, int(max_retries)) + 1
        last_exc: Optional[BaseException] = None

        with httpx.Client(transport=self._transport) as client:
            for attempt in range(attempts):
                try:
                    response = client.post(url, headers=headers, json=payload, timeout=timeout)
                    if response.status_code < 400 or not retry_predicate(response.status_code):
                        outcome = "success" if response.status_code < 400 else f"http_{response.status_code}"
                        self._audit.record(
                            EgressAuditEvent(
                                event_type="egress_http",
                                provider_id=provider_id,
                                destination_host=host,
                                tenant_id=tenant_id,
                                model=model,
                                data_class=data_class,
                                outcome=outcome,
                                recorded_at=EgressAuditLog.now_iso(),
                                detail=f"attempt={attempt + 1}",
                            )
                        )
                        return response
                    if attempt + 1 >= attempts:
                        logger.warning(
                            "egress HTTP failed provider=%s host=%s status=%s attempts=%s",
                            provider_id,
                            host,
                            response.status_code,
                            attempts,
                        )
                        self._audit.record(
                            EgressAuditEvent(
                                event_type="egress_http",
                                provider_id=provider_id,
                                destination_host=host,
                                tenant_id=tenant_id,
                                model=model,
                                data_class=data_class,
                                outcome=f"http_{response.status_code}",
                                recorded_at=EgressAuditLog.now_iso(),
                                detail="retries_exhausted",
                            )
                        )
                        return response
                    response.close()
                except httpx.TimeoutException:
                    last_exc = httpx.TimeoutException("egress timeout")
                    if attempt + 1 >= attempts:
                        self._record_failure(host, provider_id, tenant_id, model, data_class, "timeout")
                        raise
                except httpx.HTTPError as exc:
                    last_exc = exc
                    logger.warning(
                        "egress transport error provider=%s host=%s error_type=%s",
                        provider_id,
                        host,
                        type(exc).__name__,
                    )
                    if attempt + 1 >= attempts:
                        self._record_failure(host, provider_id, tenant_id, model, data_class, "transport_error")
                        raise

                self._sleep_backoff(attempt)

        if last_exc:
            raise last_exc
        raise RuntimeError("egress post_json failed without response")

    def _record_failure(
        self,
        host: str,
        provider_id: str,
        tenant_id: str,
        model: str,
        data_class: str,
        outcome: str,
    ) -> None:
        self._audit.record(
            EgressAuditEvent(
                event_type="egress_http",
                provider_id=provider_id,
                destination_host=host,
                tenant_id=tenant_id,
                model=model,
                data_class=data_class,
                outcome=outcome,
                recorded_at=EgressAuditLog.now_iso(),
            )
        )

    @staticmethod
    def _sleep_backoff(attempt: int) -> None:
        import random
        import time

        base = 0.25 * (2**attempt)
        time.sleep(base + random.uniform(0.0, 0.25))