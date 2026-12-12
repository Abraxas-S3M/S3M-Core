"""UMLS UTS REST connector — licence agreement required; SNOMED gated separately."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, List, Optional

from src.medical.knowledge.connector import KnowledgeRecord, utc_now_iso
from src.medical.terminology.connectors.base import TerminologyKnowledgeConnector
from src.medical.terminology.egress import TerminologyEgressClient
from src.medical.terminology.knowledge_plugins import register_connector
from src.medical.terminology.source_config import TerminologySourceConfig

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "umls"


@register_connector("umls")
class UmlsConnector(TerminologyKnowledgeConnector):
    source_id = "umls"

    def __init__(self, *, cfg: TerminologySourceConfig, egress: TerminologyEgressClient) -> None:
        super().__init__(cfg=cfg)
        self._egress = egress

    def _api_key(self) -> Optional[str]:
        if not self._cfg.api_key_env:
            return None
        return (os.environ.get(self._cfg.api_key_env) or "").strip() or None

    def _fixture(self) -> dict:
        return json.loads((_FIXTURE / "search.json").read_text(encoding="utf-8"))

    def search(self, text: str) -> List[KnowledgeRecord]:
        q = text.strip() or "diabetes mellitus"
        key = self._api_key()
        params: Dict[str, str] = {"string": q, "pageSize": "5"}
        if key:
            params["apiKey"] = key
        doc = self._egress.get_json(f"{self._cfg.base_url}search/current", params=params)
        parsed = self._parse(doc)
        if parsed:
            return parsed
        return [self._row((self._fixture().get("results") or [{}])[0])]

    def lookup(self, code: str) -> List[KnowledgeRecord]:
        cui = code.strip().upper()
        key = self._api_key()
        params: Dict[str, str] = {}
        if key:
            params["apiKey"] = key
        doc = self._egress.get_json(f"{self._cfg.base_url}content/current/CUI/{cui}", params=params)
        if isinstance(doc, dict) and doc.get("result"):
            result = doc["result"]
            name = str(result.get("name") or cui)
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=cui,
                    title=name,
                    url=f"https://uts.nlm.nih.gov/uts/umls/concept/{cui}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(result.get("version") or "umls-live"),
                    licence=self.licence,
                    payload=result,
                )
            ]
        for row in self._fixture().get("results") or []:
            if str(row.get("cui") or "").upper() == cui:
                return [self._row(row)]
        return []

    def _parse(self, doc: object) -> List[KnowledgeRecord]:
        if not isinstance(doc, dict):
            return []
        out: List[KnowledgeRecord] = []
        for row in (doc.get("result") or {}).get("results") or []:
            if not isinstance(row, dict):
                continue
            cui = str(row.get("ui") or row.get("cui") or "")
            if cui:
                out.append(self._row({"cui": cui, "name": row.get("name"), "synonyms": row.get("synonyms") or []}))
        return out[:5]

    def _row(self, row: dict) -> KnowledgeRecord:
        cui = str(row.get("cui") or "C0011849")
        return KnowledgeRecord(
            source_id=self.source_id,
            record_id=cui,
            title=str(row.get("name") or cui),
            url=f"https://uts.nlm.nih.gov/uts/umls/concept/{cui}",
            retrieved_at=utc_now_iso(),
            source_version=str(row.get("version") or "umls-synthetic"),
            licence=self.licence,
            payload=dict(row),
        )
