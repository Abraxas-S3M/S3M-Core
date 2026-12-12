"""WHO ICD-11 API connector — OAuth2 client credentials from environment."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional

from src.medical.knowledge.connector import KnowledgeRecord, utc_now_iso
from src.medical.terminology.egress import TerminologyEgressClient
from src.medical.terminology.connectors.base import TerminologyKnowledgeConnector
from src.medical.terminology.knowledge_plugins import register_connector
from src.medical.terminology.source_config import TerminologySourceConfig

_REPO = Path(__file__).resolve().parents[4]
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "icd11"


@register_connector("icd11")
class Icd11Connector(TerminologyKnowledgeConnector):
    source_id = "icd11"

    def __init__(self, *, cfg: TerminologySourceConfig, egress: TerminologyEgressClient) -> None:
        super().__init__(cfg=cfg)
        self._egress = egress

    def _token(self) -> Optional[str]:
        if not self._cfg.client_id_env or not self._cfg.client_secret_env:
            return None
        cid = (os.environ.get(self._cfg.client_id_env) or "").strip()
        secret = (os.environ.get(self._cfg.client_secret_env) or "").strip()
        if not cid or not secret:
            return None
        doc = self._egress.post_form(
            f"{self._cfg.base_url}access/token",
            data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret},
        )
        if isinstance(doc, dict):
            return str(doc.get("access_token") or "") or None
        return None

    def _fixture(self) -> dict:
        return json.loads((_FIXTURE / "search.json").read_text(encoding="utf-8"))

    def search(self, text: str) -> List[KnowledgeRecord]:
        q = text.strip() or "diabetes"
        headers = {}
        token = self._token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        doc = self._egress.get_json(
            f"{self._cfg.base_url}entity/search",
            params={"q": q, "useFlexisearch": "true"},
            headers=headers or None,
        )
        out = self._parse_search(doc)
        if out:
            return out
        return [self._row((self._fixture().get("results") or [{}])[0])]

    def lookup(self, code: str) -> List[KnowledgeRecord]:
        entity_id = code.strip()
        headers = {}
        token = self._token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        doc = self._egress.get_json(f"{self._cfg.base_url}entity/{entity_id}", headers=headers or None)
        if isinstance(doc, dict) and doc.get("title"):
            return [self._entity(doc, entity_id)]
        for row in self._fixture().get("results") or []:
            if str(row.get("id") or "") == entity_id:
                return [self._row(row)]
        return []

    def _parse_search(self, doc: object) -> List[KnowledgeRecord]:
        if not isinstance(doc, dict):
            return []
        entities = doc.get("destinationEntities") or doc.get("results") or []
        out: List[KnowledgeRecord] = []
        for row in entities[:5]:
            if not isinstance(row, dict):
                continue
            eid = str(row.get("id") or row.get("theCode") or "")
            if eid:
                out.append(self._entity(row, eid))
        return out

    def _entity(self, row: dict, entity_id: str) -> KnowledgeRecord:
        title = str(row.get("title") or row.get("label") or entity_id)
        return KnowledgeRecord(
            source_id=self.source_id,
            record_id=entity_id,
            title=title,
            url=str(row.get("browserUrl") or f"https://icd.who.int/browse/{entity_id}"),
            retrieved_at=utc_now_iso(),
            source_version=str(row.get("releaseId") or "icd11-synthetic"),
            licence=self.licence,
            payload=dict(row),
        )

    def _row(self, row: dict) -> KnowledgeRecord:
        return self._entity(row, str(row.get("id") or "45537004"))
