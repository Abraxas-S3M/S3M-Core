"""MeSH descriptor lookup via NLM id.nlm.nih.gov (fixture-backed in CI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from src.medical.knowledge.connector import KnowledgeRecord, utc_now_iso
from src.medical.terminology.egress import TerminologyEgressClient
from src.medical.terminology.connectors.base import TerminologyKnowledgeConnector
from src.medical.terminology.knowledge_plugins import register_connector
from src.medical.terminology.source_config import TerminologySourceConfig

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "mesh"


@register_connector("mesh")
class MeshConnector(TerminologyKnowledgeConnector):
    source_id = "mesh"

    def __init__(self, *, cfg: TerminologySourceConfig, egress: TerminologyEgressClient) -> None:
        super().__init__(cfg=cfg)
        self._egress = egress

    def _fixture_index(self) -> dict:
        return json.loads((_FIXTURE / "search.json").read_text(encoding="utf-8"))

    def search(self, text: str) -> List[KnowledgeRecord]:
        q = text.strip().lower()
        doc = self._egress.get_json(f"{self._cfg.base_url}lookup/descriptor", params={"label": q or "diabetes"})
        if isinstance(doc, dict) and doc.get("resource"):
            return self._from_rdf(doc, record_id=str(doc.get("id") or "D000001"))
        # Offline slice when egress transport maps to fixtures.
        index = self._fixture_index()
        out: List[KnowledgeRecord] = []
        for row in index.get("results") or []:
            label = str(row.get("label") or "").lower()
            if q and q not in label:
                continue
            out.append(self._row_to_record(row))
        return out[:5] if out else [self._row_to_record((index.get("results") or [{}])[0])]

    def lookup(self, code: str) -> List[KnowledgeRecord]:
        descriptor_id = code.strip().upper()
        doc = self._egress.get_json(f"{self._cfg.base_url}mesh/{descriptor_id}.json")
        if isinstance(doc, dict) and doc.get("label"):
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=descriptor_id,
                    title=str(doc.get("label")),
                    url=f"https://meshb.nlm.nih.gov/record/ui?ui={descriptor_id}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("version") or "mesh-synthetic"),
                    licence=self.licence,
                    payload=doc,
                )
            ]
        index = self._fixture_index()
        for row in index.get("results") or []:
            if str(row.get("id") or "").upper() == descriptor_id:
                return [self._row_to_record(row)]
        return []

    def _row_to_record(self, row: dict) -> KnowledgeRecord:
        rid = str(row.get("id") or "D000001")
        return KnowledgeRecord(
            source_id=self.source_id,
            record_id=rid,
            title=str(row.get("label") or rid),
            url=f"https://meshb.nlm.nih.gov/record/ui?ui={rid}",
            retrieved_at=utc_now_iso(),
            source_version=str(row.get("version") or "mesh-synthetic"),
            licence=self.licence,
            payload=dict(row),
        )

    def _from_rdf(self, doc: dict, *, record_id: str) -> List[KnowledgeRecord]:
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=record_id,
                title=str(doc.get("label") or record_id),
                url=str(doc.get("url") or f"https://meshb.nlm.nih.gov/record/ui?ui={record_id}"),
                retrieved_at=utc_now_iso(),
                source_version=str(doc.get("version") or "mesh-live"),
                licence=self.licence,
                payload=doc,
            )
        ]
