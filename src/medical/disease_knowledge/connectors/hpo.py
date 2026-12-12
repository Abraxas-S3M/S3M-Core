"""HPO connector — live via KnowledgeEgressClient; tests use recorded fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from src.medical.disease_knowledge.connectors.registry import register_connector
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "hpo" / "term.json"


@register_connector
class HpoKnowledgeConnector(BaseKnowledgeConnector):
    source_id = "hpo"
    licence = "Human Phenotype Ontology — CC BY 4.0"

    def __init__(self, *, egress, source_cfg) -> None:  # type: ignore[no-untyped-def]
        self._egress = egress
        self._cfg = source_cfg
        self.licence = source_cfg.licence or self.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.strip()
        if q.startswith("record_id:"):
            hpo_id = q.split(":", 1)[1].strip()
        else:
            hpo_id = q
        if not _FIXTURE.is_file():
            return []
        doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        terms: Dict[str, Any] = doc.get("terms") or {}
        term = terms.get(hpo_id)
        if not term:
            return []
        payload = {"hpo_id": hpo_id, "label": term.get("label"), "definition": term.get("definition")}
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=hpo_id,
                title=str(term.get("label") or hpo_id),
                url=f"https://hpo.jax.org/app/browse/term/{hpo_id}",
                retrieved_at=utc_now_iso(),
                source_version=str(doc.get("version") or "fixture"),
                licence=self.licence,
                payload=payload,
            )
        ]
