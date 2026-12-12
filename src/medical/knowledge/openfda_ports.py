"""openFDA fixture-backed ports for MEDX engines — no duplicate HTTP clients."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "knowledge" / "openfda"


def _load(name: str) -> Dict[str, Any]:
    path = _FIXTURE_ROOT / name
    if not path.is_file():
        return {"results": []}
    return json.loads(path.read_text(encoding="utf-8"))


def label_interaction_evidence(brand_query: str) -> List[Dict[str, Any]]:
    """SPL boxed_warning and drug_interactions sections from recorded openFDA label payloads."""
    doc = _load("labels.json")
    out: List[Dict[str, Any]] = []
    q = brand_query.strip().lower()
    for row in doc.get("results") or []:
        openfda = row.get("openfda") or {}
        brands = [str(b).lower() for b in openfda.get("brand_name") or []]
        if q and brands and q not in brands and not any(q in b for b in brands):
            continue
        out.append(
            {
                "record_id": str(row.get("id") or row.get("set_id") or ""),
                "boxed_warning": list(row.get("boxed_warning") or []),
                "drug_interactions": list(row.get("drug_interactions") or []),
                "source_id": "openfda",
                "source_version": "openfda:label",
            }
        )
    return out


def drug_enforcement_recalls(product_term: str) -> List[Dict[str, Any]]:
    doc = _load("drug_enforcement.json")
    term = product_term.strip().lower()
    rows: List[Dict[str, Any]] = []
    for row in doc.get("results") or []:
        desc = str(row.get("product_description") or "").lower()
        if term and term not in desc:
            continue
        rows.append(dict(row))
    return rows


def food_enforcement_recalls(product_term: str) -> List[Dict[str, Any]]:
    doc = _load("food_enforcement.json")
    term = product_term.strip().lower()
    rows: List[Dict[str, Any]] = []
    for row in doc.get("results") or []:
        desc = str(row.get("product_description") or "").lower()
        if term and term not in desc:
            continue
        rows.append(dict(row))
    return rows


def faers_event_signals(drug_term: str) -> List[Dict[str, Any]]:
    doc = _load("drug_event.json")
    term = drug_term.strip().lower()
    rows: List[Dict[str, Any]] = []
    for row in doc.get("results") or []:
        rows.append(
            {
                **dict(row),
                "faers_signal_notice": (
                    "FAERS counts are disproportionality signals only — not evidence of causation."
                ),
            }
        )
        if term:
            break
    return rows
