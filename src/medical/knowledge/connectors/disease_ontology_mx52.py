"""Mondo / Orphanet knowledge plug-ins (MX-52) — shared fixture pattern with disease_knowledge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from src.medical.knowledge.config import KnowledgeSourceConfig
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.plugins import register_connector

_REPO = Path(__file__).resolve().parents[4]


@register_connector("mondo")
class MondoConnector(BaseKnowledgeConnector):
    source_id = "mondo"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        fixture = _REPO / "fixtures" / "medical" / "knowledge" / "mondo" / "search.json"
        if fixture.is_file():
            doc = json.loads(fixture.read_text(encoding="utf-8"))
        else:
            doc = self._egress.get_json(f"{self._cfg.base_url}search", params={"q": query})
        q = query.lower()
        out: List[KnowledgeRecord] = []
        for row in doc.get("results") or []:
            label = str(row.get("label") or "")
            if q and q not in label.lower() and q not in str(row.get("id") or "").lower():
                continue
            mondo_id = str(row["id"])
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=mondo_id,
                    title=label,
                    url=f"http://purl.obolibrary.org/obo/{mondo_id.replace(':', '_')}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("version") or "mondo"),
                    licence=self.licence,
                    payload=dict(row),
                )
            )
        return out[:5]


@register_connector("orphanet")
class OrphanetConnector(BaseKnowledgeConnector):
    source_id = "orphanet"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        fixture = _REPO / "fixtures" / "medical" / "knowledge" / "orphanet" / "disease.json"
        if fixture.is_file():
            doc = json.loads(fixture.read_text(encoding="utf-8"))
        else:
            doc = self._egress.get_json(f"{self._cfg.base_url}disease", params={"q": query})
        orpha = str(doc.get("orpha_id") or "ORPHA:324")
        if (
            query.strip()
            and query.lower() not in str(doc.get("label", "")).lower()
            and orpha not in query
            and not query.startswith("record_id:")
        ):
            return []
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=orpha,
                title=str(doc.get("label") or orpha),
                url=f"https://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&Expert={orpha.split(':')[-1]}",
                retrieved_at=utc_now_iso(),
                source_version=str(doc.get("version") or "orphanet"),
                licence=self.licence,
                payload=dict(doc),
            )
        ]
