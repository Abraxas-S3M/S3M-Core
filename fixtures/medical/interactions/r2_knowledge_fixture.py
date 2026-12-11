"""Illustrative interaction knowledge for R2 tests only — not a clinical knowledge base."""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Mapping, TYPE_CHECKING

if TYPE_CHECKING:
    from src.medical.knowledge.service import KnowledgeService

R2_KNOWLEDGE: Dict[str, Dict] = {
    "simvastatin": {
        "kind": "drug",
        "substrate": {"CYP3A4": "sensitive", "SLCO1B1": "sensitive"},
        "classes": {"statin"},
    },
    "atorvastatin": {
        "kind": "drug",
        "substrate": {"CYP3A4": "moderate"},
        "classes": {"statin"},
    },
    "rosuvastatin": {
        "kind": "drug",
        "substrate": {"SLCO1B1": "moderate"},
        "classes": {"statin"},
    },
    "clarithromycin": {
        "kind": "drug",
        "inhibits": {"CYP3A4": "strong"},
    },
    "warfarin": {
        "kind": "drug",
        "substrate": {"CYP2C9": "sensitive"},
        "pd": {"bleeding"},
        "food_sensitive": {"vitamin_k"},
    },
    "clopidogrel": {
        "kind": "drug",
        "prodrug_activated_by": {"CYP2C19"},
        "pd": {"bleeding"},
    },
    "metformin": {"kind": "drug", "pd": {"hypoglycaemia_low"}},
    "st_johns_wort": {
        "kind": "botanical",
        "induces": {"CYP3A4": "strong"},
        "pd": {"serotonergic"},
    },
    "ginkgo": {"kind": "botanical", "pd": {"bleeding"}},
    "berberine": {
        "kind": "nutraceutical",
        "inhibits": {"CYP3A4": "moderate", "CYP2D6": "moderate"},
        "pd": {"hypoglycaemia_low"},
    },
    "red_yeast_rice": {
        "kind": "nutraceutical",
        "classes": {"statin"},
        "substrate": {"CYP3A4": "moderate"},
    },
    "grapefruit": {"kind": "food", "inhibits": {"CYP3A4": "moderate"}},
    "leafy_greens_high_vitamin_k": {"kind": "food", "provides": {"vitamin_k"}},
    "sertraline": {"kind": "drug", "pd": {"serotonergic"}},
}

_CYP_IN_TEXT = re.compile(r"\bCYP([23][ACD][19]|2D6|3A4)\b", re.IGNORECASE)
_INTERACTION_SOURCES = ("dailymed", "rxnorm", "openfda")


def _normalize_item_key(term: str) -> str:
    return term.strip().lower().replace(" ", "_")


def _edge_from_knowledge_row(
    term: str,
    source_id: str,
    row: Mapping[str, Any],
    *,
    licence: str,
) -> Dict[str, Any]:
    payload = dict(row.get("payload") or {})
    text_blobs = [
        str(row.get("title") or ""),
        str(payload.get("title") or ""),
        str(payload.get("description") or ""),
        " ".join(str(x) for x in (payload.get("drug_interactions") or []) if x),
    ]
    joined = " ".join(text_blobs)
    substrates: Dict[str, str] = {}
    for match in _CYP_IN_TEXT.finditer(joined):
        substrates[f"CYP{match.group(1).upper()}"] = "moderate"
    edge: Dict[str, Any] = {
        "kind": "drug",
        "knowledge_provenance": {
            "source_id": str(row.get("source_id") or source_id),
            "record_id": str(row.get("record_id") or ""),
            "url": str(row.get("url") or ""),
            "retrieved_at": str(row.get("retrieved_at") or ""),
            "source_version": str(row.get("source_version") or ""),
            "licence": str(row.get("licence") or licence),
            "content_sha256": str(row.get("content_sha256") or ""),
        },
    }
    if substrates:
        edge["substrate"] = substrates
    openfda = payload.get("openfda") if isinstance(payload.get("openfda"), dict) else {}
    brand_names = openfda.get("brand_name") if isinstance(openfda.get("brand_name"), list) else []
    if brand_names:
        edge.setdefault("classes", set())
        if isinstance(edge["classes"], set):
            edge["classes"].add("labeled_drug")
    return edge


def build_r2_knowledge_from_service(
    service: "KnowledgeService",
    terms: Iterable[str],
) -> Dict[str, Dict]:
    """Build R2 mechanism rows from DailyMed, RxNorm, and openFDA label knowledge records."""
    knowledge: Dict[str, Dict] = {}
    for term in terms:
        key = _normalize_item_key(term)
        if not key:
            continue
        for source_id in _INTERACTION_SOURCES:
            out = service.search(source_id, term)
            licence = str(out.get("licence") or "")
            for row in out.get("results") or []:
                edge = _edge_from_knowledge_row(term, source_id, row, licence=licence)
                if len(edge) > 2 or edge.get("substrate"):
                    knowledge[key] = edge
                    break
            if key in knowledge:
                break
    return knowledge


def resolve_r2_knowledge(
    service: "KnowledgeService | None" = None,
    *,
    terms: Iterable[str] | None = None,
) -> Dict[str, Dict]:
    """Fixture by default; optional live knowledge graph edges when backend=live."""
    from src.medical.knowledge.module_backend import resolve_knowledge_backend

    mode = resolve_knowledge_backend("interactions", required_sources=_INTERACTION_SOURCES)
    if mode != "live" or service is None:
        return dict(R2_KNOWLEDGE)
    merged = dict(R2_KNOWLEDGE)
    merged.update(build_r2_knowledge_from_service(service, terms or ("simvastatin", "aspirin")))
    return merged
