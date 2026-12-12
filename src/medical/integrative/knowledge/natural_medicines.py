"""Licensed Natural Medicines adapter — fake until Abraxas contract + licence_cleared."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from src.medical.integrative.knowledge.config import IntegrativeKnowledgeConfig

_REPO = Path(__file__).resolve().parents[4]
_FAKE_FIXTURE = _REPO / "fixtures" / "medical" / "integrative_knowledge" / "natural_medicines" / "fake.json"


class NaturalMedicinesAdapter:
    """Subscription database — disabled unless operator sets licence_cleared."""

    def __init__(self, cfg: IntegrativeKnowledgeConfig) -> None:
        self._cfg = cfg

    def is_enabled(self) -> bool:
        return self._cfg.is_operable("natural_medicines")

    def search(self, query: str) -> List[Dict[str, Any]]:
        if not self.is_enabled():
            return []
        if not _FAKE_FIXTURE.is_file():
            return []
        rows = json.loads(_FAKE_FIXTURE.read_text(encoding="utf-8"))
        key = query.lower()
        return [r for r in rows if key in r.get("name", "").lower() or key in r.get("synonyms", "").lower()]
