"""Narrow knowledge seam — RxNorm + DSLD via MX-05 without duplicating HTTP clients."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

from src.medical.knowledge.module_backend import resolve_knowledge_backend

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "med_rec"
_MED_REC_SOURCES = ("rxnorm", "dsld")


@dataclass(frozen=True)
class RxNormMatch:
    rxcui: str
    display_name: str
    tty: str
    source_query: str


class MedRecKnowledgePort(Protocol):
    def normalize_drug_name(self, name: str) -> Optional[RxNormMatch]:
        ...

    def normalize_rxcui(self, rxcui: str) -> Optional[RxNormMatch]:
        ...

    def supplement_ingredients(self, dsld_record_id: str) -> List[Dict[str, Any]]:
        ...


def _normalize_query(name: str) -> str:
    return " ".join(name.split()).strip().lower()


class FixtureMedRecKnowledgePort:
    """Recorded RxNorm + DSLD payloads for tests — no outbound network."""

    def __init__(self, fixture_root: Path | None = None) -> None:
        root = fixture_root or _FIXTURE_ROOT
        self._rxnorm = self._load_json(root / "rxnorm_recorded.json")
        self._dsld = self._load_json(root / "dsld_recorded.json")

    @staticmethod
    def _load_json(path: Path) -> Dict[str, Any]:
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def normalize_drug_name(self, name: str) -> Optional[RxNormMatch]:
        q = _normalize_query(name)
        if not q:
            return None
        block = (self._rxnorm.get("search_by_normalized_query") or {}).get(q)
        if not isinstance(block, dict):
            return None
        rxcui = str(block.get("rxcui") or "")
        if not rxcui:
            return None
        return RxNormMatch(
            rxcui=rxcui,
            display_name=str(block.get("display_name") or name),
            tty=str(block.get("tty") or "IN"),
            source_query=q,
        )

    def normalize_rxcui(self, rxcui: str) -> Optional[RxNormMatch]:
        token = rxcui.strip()
        if not token.isdigit():
            return None
        block = (self._rxnorm.get("rxcui_properties") or {}).get(token)
        if isinstance(block, dict):
            return RxNormMatch(
                rxcui=token,
                display_name=str(block.get("display_name") or f"RxCUI {token}"),
                tty=str(block.get("tty") or "RXCUI"),
                source_query=token,
            )
        return RxNormMatch(rxcui=token, display_name=f"RxCUI {token}", tty="RXCUI", source_query=token)

    def supplement_ingredients(self, dsld_record_id: str) -> List[Dict[str, Any]]:
        rid = dsld_record_id.strip()
        if not rid:
            return []
        block = self._dsld.get(rid)
        if not isinstance(block, dict):
            return []
        ingredients = block.get("ingredients")
        if isinstance(ingredients, list):
            return [dict(x) for x in ingredients if isinstance(x, dict)]
        return []


class DefaultMedRecKnowledgePort:
    """Uses `get_knowledge_service()` when module backend is live and egress is permitted."""

    def normalize_drug_name(self, name: str) -> Optional[RxNormMatch]:
        from src.medical.knowledge import get_knowledge_service

        q = " ".join(name.split()).strip()
        if not q:
            return None
        svc = get_knowledge_service()
        doc = svc.search("rxnorm", q)
        results = doc.get("results") or []
        if not results:
            return None
        top = results[0]
        payload = top.get("payload") or top
        rxcui = str(top.get("record_id") or payload.get("rxcui") or "")
        if not rxcui:
            return None
        display = str(top.get("title") or payload.get("name") or name)
        tty = str(payload.get("tty") or top.get("source_version") or "IN")
        return RxNormMatch(rxcui=rxcui, display_name=display, tty=tty, source_query=q)

    def normalize_rxcui(self, rxcui: str) -> Optional[RxNormMatch]:
        from src.medical.knowledge import get_knowledge_service

        token = rxcui.strip()
        if not token.isdigit():
            return None
        svc = get_knowledge_service()
        doc = svc.get_record("rxnorm", token)
        if doc.get("found") and isinstance(doc.get("record"), dict):
            rec = doc["record"]
            payload = rec.get("payload") or rec
            if isinstance(payload, dict) and payload.get("properties"):
                payload = payload["properties"]
            name = str(rec.get("title") or (payload.get("name") if isinstance(payload, dict) else None) or f"RxCUI {token}")
            tty = str((payload.get("tty") if isinstance(payload, dict) else None) or rec.get("source_version") or "RXCUI")
            return RxNormMatch(rxcui=token, display_name=name, tty=tty, source_query=token)
        search_doc = svc.search("rxnorm", f"record_id:{token}")
        results = search_doc.get("results") or []
        if results and isinstance(results[0], dict):
            top = results[0]
            payload = top.get("payload") or top
            name = str(top.get("title") or payload.get("name") or f"RxCUI {token}")
            tty = str(payload.get("tty") or top.get("source_version") or "RXCUI")
            return RxNormMatch(rxcui=token, display_name=name, tty=tty, source_query=token)
        return RxNormMatch(rxcui=token, display_name=f"RxCUI {token}", tty="RXCUI", source_query=token)

    def supplement_ingredients(self, dsld_record_id: str) -> List[Dict[str, Any]]:
        from src.medical.knowledge import get_knowledge_service

        rid = dsld_record_id.strip()
        if not rid:
            return []
        svc = get_knowledge_service()
        doc = svc.get_record("dsld", rid)
        if not doc.get("found", True):
            return []
        record = doc.get("record") or {}
        payload = record.get("payload") if isinstance(record, dict) else {}
        if not isinstance(payload, dict):
            payload = record if isinstance(record, dict) else {}
        ingredients = payload.get("ingredients")
        if isinstance(ingredients, list):
            return [dict(x) for x in ingredients if isinstance(x, dict)]
        # Recorded fixture shape omits ingredients — fall back to label title only.
        label = str(payload.get("fullName") or record.get("title") or rid)
        return [{"name": label, "amount": None}]


_port: Optional[MedRecKnowledgePort] = None


def get_med_rec_knowledge_port() -> MedRecKnowledgePort:
    global _port
    if _port is None:
        mode = resolve_knowledge_backend("med_rec", required_sources=_MED_REC_SOURCES)
        _port = DefaultMedRecKnowledgePort() if mode == "live" else FixtureMedRecKnowledgePort()
    return _port


def set_med_rec_knowledge_port_for_tests(port: MedRecKnowledgePort) -> None:
    global _port
    _port = port


def reset_med_rec_knowledge_port_cache() -> None:
    global _port
    _port = None
