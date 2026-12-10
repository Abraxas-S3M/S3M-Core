"""
Private-network URL policy for vLLM OpenAI-compatible endpoints.

Kept import-light so MEDX adapters can enforce MG-02 hostname rules without pulling
the full ``llm_core`` package (numpy, training hooks, etc.).
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from urllib.parse import urlparse

logger = logging.getLogger("s3m.backends.vllm")

_PRIVATE_HOST_PATTERNS = (
    re.compile(r"\.local$", re.IGNORECASE),
    re.compile(r"\.internal$", re.IGNORECASE),
    re.compile(r"\.svc$", re.IGNORECASE),
    re.compile(r"\.cluster\.local$", re.IGNORECASE),
)


class VllmUrlPolicyError(ValueError):
    """Base URL failed private-network / allowlist policy."""


def is_private_or_allowed_host(hostname: str, internal_hostnames: frozenset[str] | set[str]) -> bool:
    """
    Return True when ``hostname`` is suitable for tactically scoped inference.

    Public internet hostnames are refused unless explicitly listed in the internal allowlist
    (e.g. split-horizon DNS names that do not resolve on the public internet).
    """
    if not hostname:
        return False

    normalized = hostname.strip().lower().rstrip(".")
    if normalized in {"localhost", "127.0.0.1", "::1"}:
        return True

    if normalized in {h.strip().lower() for h in internal_hostnames}:
        return True

    for pattern in _PRIVATE_HOST_PATTERNS:
        if pattern.search(normalized):
            return True

    try:
        addr = ipaddress.ip_address(normalized)
        return addr.is_private or addr.is_loopback or addr.is_link_local
    except ValueError:
        pass

    try:
        for family in (socket.AF_INET, socket.AF_INET6):
            try:
                infos = socket.getaddrinfo(normalized, None, family, socket.SOCK_STREAM)
            except socket.gaierror:
                continue
            if not infos:
                continue
            all_private = True
            for info in infos:
                ip_str = info[4][0]
                try:
                    ip = ipaddress.ip_address(ip_str)
                except ValueError:
                    all_private = False
                    break
                if not (ip.is_private or ip.is_loopback or ip.is_link_local):
                    all_private = False
                    break
            if all_private and infos:
                return True
    except OSError:
        logger.debug("DNS resolution failed for host policy check: %s", normalized, exc_info=True)

    return False


def validate_vllm_base_url(base_url: str, internal_hostnames: frozenset[str] | set[str] | None = None) -> str:
    """Normalize and validate the OpenAI-compatible base URL."""
    if not base_url or not str(base_url).strip():
        raise VllmUrlPolicyError("base_url must be configured")

    parsed = urlparse(str(base_url).strip())
    if parsed.scheme not in {"http", "https"}:
        raise VllmUrlPolicyError(f"unsupported URL scheme: {parsed.scheme!r}")

    host = parsed.hostname
    if host is None:
        raise VllmUrlPolicyError("base_url missing hostname")

    allowlist = internal_hostnames or frozenset()
    if not is_private_or_allowed_host(host, allowlist):
        raise VllmUrlPolicyError(
            f"refusing public or non-allowlisted inference host: {host!r}"
        )

    normalized = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    return normalized