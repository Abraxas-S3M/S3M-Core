"""Bounded-memory Hugging Face artifact streaming (no trust_remote_code)."""

from __future__ import annotations

import os
import re
import hashlib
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
    byte_offset: int = 0,
    byte_limit: Optional[int] = None,
) -> Tuple[Iterator[bytes], int]:
    """Yield chunks from Hugging Face with redirect host enforcement and optional Range."""
    url, size = resolve_hf_download_url(repo_id=repo_id, filename=filename, revision=revision)
    if byte_offset and byte_offset >= size and size > 0:
        raise ValueError(f"byte_offset {byte_offset} beyond content-length {size}")
    session = requests.Session()
    session.headers.update(_headers())
    headers: dict[str, str] = {}
    if byte_offset > 0 or byte_limit is not None:
        end = (byte_offset + byte_limit - 1) if byte_limit is not None else ""
        headers["Range"] = f"bytes={byte_offset}-{end}"

    def _validate_partial_response(resp: requests.Response) -> None:
        """Resume and byte-range fetches must be HTTP 206 with a matching Content-Range."""
        if byte_offset <= 0 and byte_limit is None:
            return
        if resp.status_code != 206:
            raise ValueError(
                f"range_response_must_be_206: got {resp.status_code} for bytes={byte_offset}-"
            )
        total = size if size > 0 else None
        content_range = (resp.headers.get("Content-Range") or "").strip()
        if not content_range.startswith("bytes "):
            raise ValueError("range_response_missing_content_range")
        span, _, entity = content_range[6:].partition("/")
        if entity != "*" and total is not None and int(entity) != total:
            raise ValueError("range_response_total_length_mismatch")
        start_s, _, end_s = span.partition("-")
        if not start_s.isdigit() or not end_s.isdigit():
            raise ValueError("range_response_malformed_content_range")
        start = int(start_s)
        end = int(end_s)
        if start != byte_offset:
            raise ValueError(f"range_response_start_mismatch: expected {byte_offset} got {start}")
        expected_len = byte_limit if byte_limit is not None else ((total - byte_offset) if total else None)
        if expected_len is not None and (end - start + 1) != expected_len:
            raise ValueError("range_response_length_mismatch")

    def _gen() -> Iterator[bytes]:
        with session.get(url, stream=True, timeout=None, headers=headers) as resp:
            if resp.status_code in _REDIRECT_CODES:
                target = resp.headers.get("Location") or ""
                if target and not _host_allowed(target):
                    raise ValueError("redirect_blocked")
            if resp.status_code == 416:
                raise ValueError("range_not_satisfiable")
            _validate_partial_response(resp)
            if byte_offset <= 0 and byte_limit is None:
                resp.raise_for_status()
            elif resp.status_code != 206:
                raise ValueError(f"range_response_must_be_206: got {resp.status_code}")
            remaining = byte_limit
            for chunk in resp.iter_content(chunk_size=chunk_size):
                if not chunk:
                    continue
                if byte_limit is not None and remaining is not None:
                    if len(chunk) > remaining:
                        chunk = chunk[:remaining]
                    remaining -= len(chunk)
                yield chunk
                if byte_limit is not None and remaining is not None and remaining <= 0:
                    break

    return _gen(), size


def digest_hf_byte_range(
    *,
    repo_id: str,
    filename: str,
    revision: str,
    byte_offset: int = 0,
    byte_length: int,
    chunk_size: int = 8 * 1024 * 1024,
) -> "hashlib._Hash":
    """Hash a byte range from upstream without persisting to disk (resume prefix rebuild)."""
    digest = hashlib.sha256()
    chunks, _ = stream_hf_file(
        repo_id=repo_id,
        filename=filename,
        revision=revision,
        chunk_size=chunk_size,
        byte_offset=byte_offset,
        byte_limit=byte_length,
    )
    for block in chunks:
        digest.update(block)
    return digest


def sha256_iter(chunks: Iterator[bytes]) -> str:
    digest = hashlib.sha256()
    for block in chunks:
        digest.update(block)
    return digest.hexdigest()


def redact_url(url: str) -> str:
    """Strip signed query parameters from logs."""
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"