"""Knowledge connector seam for barcode and supplement lookups (MX-05 via MX-35)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Protocol

import httpx

from src.medical.knowledge.module_backend import knowledge_live_egress_permitted, resolve_knowledge_backend

logger = logging.getLogger("s3m.medical.patient_inputs.knowledge_bridge")

_FIXTURE_ROOT = Path("fixtures/medical/patient_inputs")
_OFF_HOST = "world.openfoodfacts.org"
_PATIENT_INPUTS_SOURCES = ("usda_fdc", "dsld")


@dataclass(frozen=True)
class BarcodeLookupResult:
    provider: str
    barcode: str
    description: str
    nutrients: list[dict[str, Any]]
    ephemeral: bool = False
    persist_allowed: bool = True
    source_id: str = ""
    record_id: str = ""
    url: str = ""
    retrieved_at: str = ""
    source_version: str = ""
    licence: str = ""
    content_sha256: str = ""


class KnowledgeConnector(Protocol):
    def lookup_food_barcode(self, barcode: str) -> Optional[BarcodeLookupResult]:
        ...

    def lookup_open_food_facts_live(self, barcode: str) -> Optional[Dict[str, Any]]:
        """Live ODbL lookup — return payload to UI only; never write to MEDX databases."""

    def lookup_dsld_product(self, product_id: str) -> Optional[Dict[str, Any]]:
        ...


def _nutrients_from_fdc_payload(payload: Dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for block in payload.get("foodNutrients") or []:
        nutrient = block.get("nutrient") or {}
        name = nutrient.get("name") or block.get("nutrientName") or "Nutrient"
        amount = block.get("amount") if block.get("amount") is not None else block.get("value")
        unit = nutrient.get("unitName") or block.get("unitName") or ""
        if amount is not None:
            out.append({"name": str(name), "amount": amount, "unit": str(unit)})
    return out


def _provenance_dict(rec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "source_id": str(rec.get("source_id") or ""),
        "record_id": str(rec.get("record_id") or ""),
        "url": str(rec.get("url") or ""),
        "retrieved_at": str(rec.get("retrieved_at") or ""),
        "source_version": str(rec.get("source_version") or ""),
        "licence": str(rec.get("licence") or ""),
        "content_sha256": str(rec.get("content_sha256") or ""),
    }


class SyntheticKnowledgeConnector:
    """Recorded USDA FDC + ephemeral OFF + DSLD fixtures (no outbound network in tests)."""

    def __init__(self, fixture_root: Path | None = None) -> None:
        self._root = fixture_root or _FIXTURE_ROOT
        self._usda = self._load_json("usda_fdc_by_barcode.json")
        self._off = self._load_json("off_live_sample.json")
        self._dsld = self._load_json("dsld_products.json")

    def _load_json(self, name: str) -> Dict[str, Any]:
        path = self._root / name
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def lookup_food_barcode(self, barcode: str) -> Optional[BarcodeLookupResult]:
        row = self._usda.get(barcode)
        if not row:
            return None
        return BarcodeLookupResult(
            provider=str(row.get("provider") or "usda_fdc"),
            barcode=barcode,
            description=str(row.get("description") or ""),
            nutrients=list(row.get("nutrients") or []),
            ephemeral=False,
            persist_allowed=True,
        )

    def lookup_open_food_facts_live(self, barcode: str) -> Optional[Dict[str, Any]]:
        row = self._off.get(barcode)
        if not row:
            return None
        return dict(row)

    def lookup_dsld_product(self, product_id: str) -> Optional[Dict[str, Any]]:
        row = self._dsld.get(product_id)
        return dict(row) if row else None


class LiveKnowledgeConnector:
    """MX-05 KnowledgeService for USDA/DSLD; Open Food Facts stays uncached ODbL live lookup."""

    def __init__(self) -> None:
        from src.medical.knowledge.service import KnowledgeService

        self._service = KnowledgeService()

    def lookup_food_barcode(self, barcode: str) -> Optional[BarcodeLookupResult]:
        out = self._service.search("usda_fdc", barcode)
        results = out.get("results") or []
        if not results:
            return None
        rec = results[0]
        payload = dict(rec.get("payload") or {})
        nutrients = _nutrients_from_fdc_payload(payload)
        if not nutrients and payload.get("description"):
            nutrients = [{"name": "Description", "amount": payload["description"], "unit": ""}]
        prov = _provenance_dict(rec)
        return BarcodeLookupResult(
            provider="usda_fdc",
            barcode=barcode,
            description=str(rec.get("title") or payload.get("description") or ""),
            nutrients=nutrients,
            ephemeral=False,
            persist_allowed=True,
            **prov,
        )

    def lookup_open_food_facts_live(self, barcode: str) -> Optional[Dict[str, Any]]:
        """ODbL live product lookup — never passes through KnowledgeService or versioned cache."""
        if not knowledge_live_egress_permitted():
            return SyntheticKnowledgeConnector().lookup_open_food_facts_live(barcode)
        url = f"https://{_OFF_HOST}/api/v2/product/{barcode}.json"
        try:
            with httpx.Client(timeout=15.0) as client:
                response = client.get(url)
                if response.status_code != 200:
                    return None
                doc = response.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            logger.warning("Open Food Facts ephemeral lookup failed for %s: %s", barcode, exc)
            return None
        product = doc.get("product") or {}
        if not product:
            return None
        return {
            "provider": "open_food_facts",
            "barcode": barcode,
            "product_name": str(product.get("product_name") or product.get("product_name_en") or ""),
            "odbl_ephemeral": True,
            "persist_allowed": False,
            "licence": "ODbL-1.0",
            "attribution": "Open Food Facts contributors — live lookup only, not cached",
        }

    def lookup_dsld_product(self, product_id: str) -> Optional[Dict[str, Any]]:
        got = self._service.get_record("dsld", product_id, use_cache=True)
        if got.get("found") and got.get("record"):
            rec = got["record"]
            body = dict(rec.get("payload") or {})
            body["knowledge_provenance"] = _provenance_dict(rec)
            body["licence"] = str(got.get("licence") or rec.get("licence") or "")
            return body
        searched = self._service.search("dsld", product_id)
        results = searched.get("results") or []
        if not results:
            return None
        rec = results[0]
        body = dict(rec.get("payload") or {})
        body["knowledge_provenance"] = _provenance_dict(rec)
        body["licence"] = str(searched.get("licence") or rec.get("licence") or "")
        return body


_connector: Optional[KnowledgeConnector] = None


def get_knowledge_connector() -> KnowledgeConnector:
    global _connector
    if _connector is None:
        mode = resolve_knowledge_backend("patient_inputs", required_sources=_PATIENT_INPUTS_SOURCES)
        _connector = LiveKnowledgeConnector() if mode == "live" else SyntheticKnowledgeConnector()
    return _connector


def set_knowledge_connector_for_tests(connector: KnowledgeConnector) -> None:
    global _connector
    _connector = connector


def reset_knowledge_connector_cache() -> None:
    global _connector
    _connector = None
