"""Shared connector helpers — always returns synthetic-safe KnowledgeRecord rows."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from src.medical.knowledge.connector import KnowledgeRecord
from src.medical.terminology.source_config import TerminologySourceConfig


class TerminologyKnowledgeConnector(ABC):
    source_id: str

    def __init__(self, *, cfg: TerminologySourceConfig) -> None:
        self._cfg = cfg
        self.licence = cfg.licence

    @abstractmethod
    def search(self, text: str) -> List[KnowledgeRecord]:
        """Free-text search within this vocabulary."""

    @abstractmethod
    def lookup(self, code: str) -> List[KnowledgeRecord]:
        """Exact code lookup."""

    def health(self) -> dict[str, str]:
        return {
            "source_id": self.source_id,
            "status": "ok",
            "licence": self.licence,
            "draft_notice": "DRAFT — clinician review required",
        }
