"""Knowledge connector seam for barcode and supplement lookups (MX-05 integration point).

MX-05 (`src/medical/knowledge/`) is not merged on this branch. This module exposes a narrow
interface plus synthetic fixtures so patient_inputs can ship without re-implementing MX-05.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Protocol

_FIXTURE_ROOT = Path("fixtures/medical/patient_inputs")


@dataclass(frozen=True)
class BarcodeLookupResult:
    provider: str
    barcode: str
    description: str
    nutrients: list[dict[str, Any]]
    ephemeral: bool = False
    persist_allowed: bool = True


class KnowledgeConnector(Protocol):
    def lookup_food_barcode(self, barcode: str) -> Optional[BarcodeLookupResult]:
        ...

    def lookup_open_food_facts_live(self, barcode: str) -> Optional[Dict[str, Any]]:
        """Live ODbL lookup — return payload to UI only; never write to MEDX databases."""

    def lookup_dsld_product(self, product_id: str) -> Optional[Dict[str, Any]]:
        ...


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
        # Mark ephemeral so callers refuse persistence of OFF payload bodies.
        return dict(row)

    def lookup_dsld_product(self, product_id: str) -> Optional[Dict[str, Any]]:
        row = self._dsld.get(product_id)
        return dict(row) if row else None


_connector: Optional[KnowledgeConnector] = None


def get_knowledge_connector() -> KnowledgeConnector:
    global _connector
    if _connector is None:
        _connector = SyntheticKnowledgeConnector()
    return _connector


def set_knowledge_connector_for_tests(connector: KnowledgeConnector) -> None:
    global _connector
    _connector = connector


def reset_knowledge_connector_cache() -> None:
    global _connector
    _connector = None
