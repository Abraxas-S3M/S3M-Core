"""Orphanet / Orphadata connector — fixture catalogue row for contract tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from src.medical.disease_knowledge.connectors.registry import register_connector
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "orphanet" / "disease.json"


@register_connector
class OrphanetKnowledgeConnector(BaseKnowledgeConnector):
    source_id = "orphanet"
    licence = "Orphanet/Orphadata — CC BY 4.0"

    def __init__(self, *, egress, source_cfg) -> None:  # type: ignore[no-untyped-def]
        self._egress = egress
        self._cfg = source_cfg
        self.licence = source_cfg.licence or self.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        if not _FIXTURE.is_file():
            return []
        doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        orpha = str(doc.get("orpha_id") or "ORPHA:324")
        if query.strip() and query.lower() not in str(doc.get("label", "")).lower() and orpha not in query:
            if not query.startswith("record_id:"):
                return []
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=orpha,
                title=str(doc.get("label") or orpha),
                url=f"https://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&Expert={orpha.split(':')[-1]}",
                retrieved_at=utc_now_iso(),
                source_version=str(doc.get("version") or "fixture"),
                licence=self.licence,
                payload=dict(doc),
            )
        ]
