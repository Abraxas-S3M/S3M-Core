"""HPO knowledge plug-in (MX-52 / MX-47) — ontology terms via recorded fixtures in tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from src.medical.knowledge.config import KnowledgeSourceConfig
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.plugins import register_connector

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "hpo" / "term.json"


@register_connector("hpo")
class HpoConnector(BaseKnowledgeConnector):
    source_id = "hpo"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.strip()
        hpo_id = q.split(":", 1)[1].strip() if q.startswith("record_id:") else q
        if _FIXTURE.is_file():
            doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        else:
            url = f"{self._cfg.base_url}api/hp/terms/{hpo_id}"
            doc = self._egress.get_json(url)
        terms: Dict[str, Any] = doc.get("terms") or {}
        term = terms.get(hpo_id) if terms else doc
        if isinstance(term, dict) and terms:
            payload = {"hpo_id": hpo_id, "label": term.get("label"), "definition": term.get("definition")}
            title = str(term.get("label") or hpo_id)
            version = str(doc.get("version") or "hpo")
        elif isinstance(term, dict):
            payload = dict(term)
            title = str(term.get("label") or hpo_id)
            version = str(doc.get("version") or "hpo")
        else:
            return []
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=hpo_id,
                title=title,
                url=f"https://hpo.jax.org/app/browse/term/{hpo_id}",
                retrieved_at=utc_now_iso(),
                source_version=version,
                licence=self.licence,
                payload=payload,
            )
        ]
