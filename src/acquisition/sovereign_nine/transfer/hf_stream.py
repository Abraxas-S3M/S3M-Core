"""Bounded-memory Hugging Face artifact streaming (no trust_remote_code)."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Iterator, Optional, Tuple
from urllib.parse import urlparse

import requests

_ALLOWED_HOST_SUFFIXES = (
    "huggingface.co",
    "hf.co",
    "cloudflarestorage.com",
    "cas-bridge.xethub.hf.co",
)

_REDIRECT_CODES = {301, 302, 303, 307, 308}


def _headers() -> dict[str, str]:
    token = (os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN") or "").strip()
    headers = {"User-Agent": "s3m-sovereign-nine-acquisition/2"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _host_allowed(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in _ALLOWED_HOST_SUFFIXES)


def resolve_hf_download_url(
    *,
    repo_id: str,
    filename: str,
    revision: str,
) -> Tuple[str, int]:
    """Resolve a single file download URL and expected size without logging secrets."""
    from huggingface_hub import hf_hub_url

    url = hf_hub_url(repo_id, filename, repo_type="model", revision=revision)
    session = requests.Session()
    session.headers.update(_headers())
    resp = session.head(url, allow_redirects=True, timeout=60)
    if resp.status_code >= 400:
        resp = session.get(url, stream=True, allow_redirects=True, timeout=60)
        resp.close()
    final = resp.url
    if not _host_allowed(final):
        raise ValueError(f"download_redirect_host_not_allowed:{urlparse(final).hostname}")
    size = int(resp.headers.get("Content-Length") or 0)
    return final, size


def stream_hf_file(
    *,
    repo_id: str,
    filename: str,
    revision: str,
    chunk_size: int = 8 * 1024 * 1024,
) -> Tuple[Iterator[bytes], int]:
    """Yield chunks from Hugging Face with redirect host enforcement."""
    url, size = resolve_hf_download_url(repo_id=repo_id, filename=filename, revision=revision)
    session = requests.Session()
    session.headers.update(_headers())

    def _gen() -> Iterator[bytes]:
        with session.get(url, stream=True, timeout=None) as resp:
            if resp.status_code in _REDIRECT_CODES:
                target = resp.headers.get("Location") or ""
                if target and not _host_allowed(target):
                    raise ValueError("redirect_blocked")
            resp.raise_for_status()
            for chunk in resp.iter_content(chunk_size=chunk_size):
                if chunk:
                    yield chunk

    return _gen(), size


def sha256_iter(chunks: Iterator[bytes]) -> str:
    digest = hashlib.sha256()
    for block in chunks:
        digest.update(block)
    return digest.hexdigest()


def redact_url(url: str) -> str:
    """Strip signed query parameters from logs."""
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"