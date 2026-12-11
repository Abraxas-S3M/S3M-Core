"""Private vLLM URL policy for MEDX MG-02 — duplicated to avoid importing ``llm_core`` package init."""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlparse

_PRIVATE_HOST_PATTERNS = (
    re.compile(r"\.local$", re.IGNORECASE),
    re.compile(r"\.internal$", re.IGNORECASE),
    re.compile(r"\.svc$", re.IGNORECASE),
    re.compile(r"\.cluster\.local$", re.IGNORECASE),
)


class MedxVllmUrlPolicyError(ValueError):
    """Base URL failed private-network / allowlist policy."""


def is_private_or_allowed_host(hostname: str, internal_hostnames: frozenset[str] | set[str]) -> bool:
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
        pass

    return False


def validate_vllm_base_url(base_url: str, internal_hostnames: frozenset[str] | set[str] | None = None) -> str:
    if not base_url or not str(base_url).strip():
        raise MedxVllmUrlPolicyError("base_url must be configured")

    parsed = urlparse(str(base_url).strip())
    if parsed.scheme not in {"http", "https"}:
        raise MedxVllmUrlPolicyError(f"unsupported URL scheme: {parsed.scheme!r}")

    host = parsed.hostname
    if host is None:
        raise MedxVllmUrlPolicyError("base_url missing hostname")

    allowlist = internal_hostnames or frozenset()
    if not is_private_or_allowed_host(host, allowlist):
        raise MedxVllmUrlPolicyError(f"refusing public or non-allowlisted inference host: {host!r}")

    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
