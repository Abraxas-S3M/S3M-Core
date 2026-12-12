"""LOINC FHIR terminology service connector (registered account credentials)."""

from __future__ import annotations

import base64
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
_FIXTURE = _REPO / "fixtures" / "medical" / "knowledge" / "loinc"


@register_connector("loinc")
class LoincConnector(TerminologyKnowledgeConnector):
    source_id = "loinc"

    def __init__(self, *, cfg: TerminologySourceConfig, egress: TerminologyEgressClient) -> None:
        super().__init__(cfg=cfg)
        self._egress = egress

    def _auth_header(self) -> Optional[Dict[str, str]]:
        if not self._cfg.username_env or not self._cfg.password_env:
            return None
        user = (os.environ.get(self._cfg.username_env) or "").strip()
        password = (os.environ.get(self._cfg.password_env) or "").strip()
        if not user or not password:
            return None
        token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        return {"Authorization": f"Basic {token}"}

    def _fixture(self) -> dict:
        return json.loads((_FIXTURE / "search.json").read_text(encoding="utf-8"))

    def search(self, text: str) -> List[KnowledgeRecord]:
        q = text.strip() or "glucose"
        headers = self._auth_header()
        doc = self._egress.get_json(
            f"{self._cfg.base_url}CodeSystem/$lookup",
            params={"system": "http://loinc.org", "code": q},
            headers=headers,
        )
        parsed = self._from_fhir(doc, fallback_code=q)
        if parsed:
            return parsed
        rows = self._fixture().get("results") or []
        return [self._row(r) for r in rows[:5]]

    def lookup(self, code: str) -> List[KnowledgeRecord]:
        loinc_code = code.strip()
        headers = self._auth_header()
        doc = self._egress.get_json(
            f"{self._cfg.base_url}CodeSystem/$lookup",
            params={"system": "http://loinc.org", "code": loinc_code},
            headers=headers,
        )
        parsed = self._from_fhir(doc, fallback_code=loinc_code)
        if parsed:
            return parsed
        for row in self._fixture().get("results") or []:
            if str(row.get("code") or "") == loinc_code:
                return [self._row(row)]
        return []

    def _from_fhir(self, doc: object, *, fallback_code: str) -> List[KnowledgeRecord]:
        if not isinstance(doc, dict):
            return []
        params = doc.get("parameter") or []
        display = ""
        for part in params:
            if isinstance(part, dict) and part.get("name") == "display":
                display = str(part.get("valueString") or "")
        if not display:
            return []
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=fallback_code,
                title=display,
                url=f"https://loinc.org/{fallback_code}",
                retrieved_at=utc_now_iso(),
                source_version="loinc-live",
                licence=self.licence,
                payload=doc,
            )
        ]

    def _row(self, row: dict) -> KnowledgeRecord:
        code = str(row.get("code") or "2345-7")
        return KnowledgeRecord(
            source_id=self.source_id,
            record_id=code,
            title=str(row.get("display") or code),
            url=f"https://loinc.org/{code}",
            retrieved_at=utc_now_iso(),
            source_version=str(row.get("version") or "loinc-synthetic"),
            licence=self.licence,
            payload=dict(row),
        )
