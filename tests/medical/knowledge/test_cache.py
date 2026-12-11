"""Versioned knowledge cache behavior."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.connector import KnowledgeRecord


def _record(title: str, payload: dict) -> KnowledgeRecord:
    return KnowledgeRecord(
        source_id="pubmed",
        record_id="38123456",
        title=title,
        url="https://example.invalid/",
        retrieved_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        source_version="2024",
        licence="test",
        payload=payload,
    )


def test_cache_appends_versions_without_overwrite(tmp_path: Path) -> None:
    cache = KnowledgeCache(tmp_path / "cache.db")
    cache.put(_record("v1", {"title": "v1"}), ttl_seconds=3600)
    cache.put(_record("v2", {"title": "v2"}), ttl_seconds=3600)
    assert cache.version_count("pubmed", "38123456") == 2
    latest = cache.get_latest_valid("pubmed", "38123456")
    assert latest is not None
    assert latest.title == "v2"


def test_cache_ttl_expires_rows(tmp_path: Path) -> None:
    cache = KnowledgeCache(tmp_path / "cache.db")
    rec = _record("ttl", {"k": 1})
    cache.put(rec, ttl_seconds=1)
    future = datetime.now(timezone.utc) + timedelta(seconds=5)
    assert cache.get_latest_valid("pubmed", "38123456", now=future) is None
