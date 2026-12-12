"""Monarch phenotype similarity — disabled at config layer unless licence_cleared; fixture only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from src.medical.disease_knowledge.connectors.registry import register_connector
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "monarch" / "similarity.json"


@register_connector
class MonarchKnowledgeConnector(BaseKnowledgeConnector):
    source_id = "monarch"
    licence = "Monarch Initiative API — see monarchinitiative.org notice"

    def __init__(self, *, egress, source_cfg) -> None:  # type: ignore[no-untyped-def]
        self._egress = egress
        self._cfg = source_cfg
        self.licence = source_cfg.licence or self.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        if not _FIXTURE.is_file():
            return []
        doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=str(doc.get("match_id") or "match-1"),
                title=str(doc.get("label") or "phenotype similarity match"),
                url="https://api.monarchinitiative.org/",
                retrieved_at=utc_now_iso(),
                source_version=str(doc.get("version") or "fixture"),
                licence=self.licence,
                payload={"query": query, **doc},
            )
        ]
