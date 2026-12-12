"""In-memory terminology cache keyed by system, code, and source version stamp."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Dict, Optional, Tuple

from src.medical.terminology.models import Concept


@dataclass
class _CacheRow:
    version_stamp: str
    concept: Concept


class TerminologyCache:
    def __init__(self) -> None:
        self._lock = Lock()
        self._lookup: Dict[Tuple[str, str], _CacheRow] = {}

    def get(self, system: str, code: str, *, version_stamp: str) -> Optional[Concept]:
        key = (system, code)
        with self._lock:
            row = self._lookup.get(key)
            if row and row.version_stamp == version_stamp:
                return row.concept
        return None

    def put(self, concept: Concept, *, version_stamp: str) -> None:
        key = (concept.system, concept.code)
        with self._lock:
            self._lookup[key] = _CacheRow(version_stamp=version_stamp, concept=concept)
