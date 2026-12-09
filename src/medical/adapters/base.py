"""Base adapter contract for MEDX upstream repositories."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict


@dataclass(frozen=True)
class AdapterStatus:
    name: str
    url: str
    target_prefix: str
    upstream_commit: str
    license_review: str
    integrated: bool
    auto_execute: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "target_prefix": self.target_prefix,
            "upstream_commit": self.upstream_commit,
            "license_review": self.license_review,
            "integrated": self.integrated,
            "auto_execute": self.auto_execute,
        }


class MedxUpstreamAdapter(ABC):
    """Phase 1: metadata and pin tracking only — operators clone outside runtime."""

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def status(self) -> AdapterStatus:
        ...