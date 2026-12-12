"""Mondo disease ontology connector — fixture-backed search for tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from src.medical.disease_knowledge.connectors.registry import register_connector
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "mondo" / "search.json"


@register_connector
class MondoKnowledgeConnector(BaseKnowledgeConnector):
    source_id = "mondo"
    licence = "Mondo Disease Ontology — CC BY 4.0"

    def __init__(self, *, egress, source_cfg) -> None:  # type: ignore[no-untyped-def]
        self._egress = egress
        self._cfg = source_cfg
        self.licence = source_cfg.licence or self.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        if not _FIXTURE.is_file():
            return []
        doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        q = query.lower()
        out: List[KnowledgeRecord] = []
        for row in doc.get("results") or []:
            label = str(row.get("label") or "")
            if q in label.lower() or q in str(row.get("id") or "").lower():
                mondo_id = str(row["id"])
                out.append(
                    KnowledgeRecord(
                        source_id=self.source_id,
                        record_id=mondo_id,
                        title=label,
                        url=f"http://purl.obolibrary.org/obo/{mondo_id.replace(':', '_')}",
                        retrieved_at=utc_now_iso(),
                        source_version=str(doc.get("version") or "fixture"),
                        licence=self.licence,
                        payload=dict(row),
                    )
                )
        return out[:5]
