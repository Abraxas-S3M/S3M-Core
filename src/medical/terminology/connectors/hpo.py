"""HPO — NLM Clinical Tables API plus offline release slice."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from src.medical.knowledge.connector import KnowledgeRecord, utc_now_iso
from src.medical.terminology.connectors.base import TerminologyKnowledgeConnector
from src.medical.terminology.egress import TerminologyEgressClient
from src.medical.terminology.knowledge_plugins import register_connector
from src.medical.terminology.source_config import TerminologySourceConfig

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE_API = _REPO / "fixtures" / "medical" / "knowledge" / "hpo_terms" / "search.json"
_OFFLINE_PACK = _REPO / "fixtures" / "medical" / "terminology" / "offline_packs" / "hpo_mini.json"


@register_connector("hpo_terms")
class HpoConnector(TerminologyKnowledgeConnector):
    source_id = "hpo_terms"

    def __init__(self, *, cfg: TerminologySourceConfig, egress: TerminologyEgressClient) -> None:
        super().__init__(cfg=cfg)
        self._egress = egress

    def search(self, text: str) -> List[KnowledgeRecord]:
        q = text.strip() or "polyuria"
        doc = self._egress.get_json(self._cfg.base_url, params={"terms": q, "maxList": "5"})
        if isinstance(doc, list):
            out = [self._clinical_tables_row(row) for row in doc[:5] if isinstance(row, list) and len(row) >= 4]
            if out:
                return out
        index = json.loads(_FIXTURE_API.read_text(encoding="utf-8"))
        return [self._fixture_row(r) for r in index.get("results") or []][:5]

    def lookup(self, code: str) -> List[KnowledgeRecord]:
        hp_id = code.strip().upper()
        if not hp_id.startswith("HP:"):
            hp_id = f"HP:{hp_id.removeprefix('HP')}"
        offline = json.loads(_OFFLINE_PACK.read_text(encoding="utf-8"))
        for row in offline.get("terms") or []:
            if str(row.get("id") or "").upper() == hp_id.upper():
                return [self._offline_row(row)]
        for row in json.loads(_FIXTURE_API.read_text(encoding="utf-8")).get("results") or []:
            if str(row.get("id") or "").upper() == hp_id.upper():
                return [self._fixture_row(row)]
        return []

    def _clinical_tables_row(self, row: list) -> KnowledgeRecord:
        hp_id = str(row[3])
        label = str(row[1])
        return KnowledgeRecord(
            source_id=self.source_id,
            record_id=hp_id,
            title=label,
            url=f"https://hpo.jax.org/app/browse/term/{hp_id}",
            retrieved_at=utc_now_iso(),
            source_version="hpo-clinical-tables",
            licence=self.licence,
            payload={"id": hp_id, "label": label, "synonyms": row[2] if len(row) > 2 else []},
        )

    def _fixture_row(self, row: dict) -> KnowledgeRecord:
        hp_id = str(row.get("id") or "HP:0000103")
        return KnowledgeRecord(
            source_id=self.source_id,
            record_id=hp_id,
            title=str(row.get("label") or hp_id),
            url=f"https://hpo.jax.org/app/browse/term/{hp_id}",
            retrieved_at=utc_now_iso(),
            source_version=str(row.get("version") or "hpo-synthetic"),
            licence=self.licence,
            payload=dict(row),
        )

    def _offline_row(self, row: dict) -> KnowledgeRecord:
        return self._fixture_row(row)
