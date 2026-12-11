"""Knowledge connector protocol — public reference data only, never clinical decisions."""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Protocol, runtime_checkable


def content_sha256(payload: Dict[str, Any]) -> str:
    """Stable hash for versioned cache rows."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class KnowledgeRecord:
    source_id: str
    record_id: str
    title: str
    url: str
    retrieved_at: str
    source_version: str
    licence: str
    payload: Dict[str, Any]
    content_sha256: str = field(default="")

    def __post_init__(self) -> None:
        if not self.content_sha256:
            object.__setattr__(self, "content_sha256", content_sha256(self.payload))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "record_id": self.record_id,
            "title": self.title,
            "url": self.url,
            "retrieved_at": self.retrieved_at,
            "source_version": self.source_version,
            "licence": self.licence,
            "payload": self.payload,
            "content_sha256": self.content_sha256,
            "draft_notice": "DRAFT — clinician review required",
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@runtime_checkable
class KnowledgeConnector(Protocol):
    source_id: str

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        """Search or list records for a free-text or structured query string."""

    def health(self) -> Dict[str, Any]:
        """Lightweight source reachability — no PHI in responses."""


class BaseKnowledgeConnector(ABC):
    """Shared helpers for NLM/NIH connectors."""

    source_id: str
    licence: str

    def health(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "status": "ok",
            "licence": self.licence,
            "draft_notice": "DRAFT — clinician review required",
        }

    def fetch_record(self, record_id: str) -> List[KnowledgeRecord]:
        """Default record lookup via id-scoped query."""
        return self.fetch(f"record_id:{record_id}")

    @abstractmethod
    def fetch(self, query: str) -> List[KnowledgeRecord]:
        raise NotImplementedError
