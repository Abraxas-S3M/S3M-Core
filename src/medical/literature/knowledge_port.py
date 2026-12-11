"""Knowledge connector port for MX-05; offline fixture implementation until MX-05 merges."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Protocol, runtime_checkable

from src.medical.literature.models import RetrievedRecord

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "literature"


@runtime_checkable
class KnowledgeConnector(Protocol):
    """MX-05-shaped connector: MeSH/PubTator normalisation and multi-source search."""

    def normalize_terms(self, terms: List[str]) -> List[str]:
        raise NotImplementedError

    def search_pubmed(self, query: str, *, limit: int = 20) -> List[RetrievedRecord]:
        raise NotImplementedError

    def search_clinical_trials(self, query: str, *, limit: int = 10) -> List[RetrievedRecord]:
        raise NotImplementedError

    def search_dailymed(self, drug_terms: List[str], *, limit: int = 5) -> List[RetrievedRecord]:
        raise NotImplementedError


def _load_bundle(name: str) -> dict:
    path = _FIXTURE_ROOT / f"{name}.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _records_from_payload(payload: dict, source: str) -> List[RetrievedRecord]:
    out: List[RetrievedRecord] = []
    for raw in payload.get("records", []):
        out.append(
            RetrievedRecord(
                ref_id=str(raw["ref_id"]),
                source=source,  # type: ignore[arg-type]
                title=str(raw.get("title", "")),
                abstract=str(raw.get("abstract", "")),
                publication_types=list(raw.get("publication_types", [])),
                mesh_terms=list(raw.get("mesh_terms", [])),
                section=str(raw.get("section", "")),
            )
        )
    return out


class FixtureKnowledgeConnector:
    """Recorded responses for tests — no outbound network."""

    def __init__(self, bundle_name: str | None = None) -> None:
        self._bundle_name = bundle_name

    def _resolve_bundle(self, query: str) -> str:
        if self._bundle_name:
            return self._bundle_name
        q = query.lower()
        if "slco1b1" in q or "statin" in q:
            return "statin_slco1b1"
        if "berberine" in q or "glycaemia" in q or "glycemic" in q:
            return "berberine_glycaemia"
        return "empty"

    def normalize_terms(self, terms: List[str]) -> List[str]:
        normalized: List[str] = []
        for term in terms:
            t = term.strip()
            if not t:
                continue
            low = t.lower()
            if low == "slco1b1":
                normalized.append("SLCO1B1")
            elif low == "statin":
                normalized.append("Hydroxymethylglutaryl-CoA Reductase Inhibitors")
            elif low == "berberine":
                normalized.append("Berberine")
            else:
                normalized.append(t)
        return normalized

    def search_pubmed(self, query: str, *, limit: int = 20) -> List[RetrievedRecord]:
        bundle = _load_bundle(self._resolve_bundle(query))
        recs = _records_from_payload(bundle.get("pubmed", {}), "pubmed")
        return recs[:limit]

    def search_clinical_trials(self, query: str, *, limit: int = 10) -> List[RetrievedRecord]:
        bundle = _load_bundle(self._resolve_bundle(query))
        recs = _records_from_payload(bundle.get("clinicaltrials", {}), "clinicaltrials")
        return recs[:limit]

    def search_dailymed(self, drug_terms: List[str], *, limit: int = 5) -> List[RetrievedRecord]:
        bundle = _load_bundle(self._resolve_bundle(" ".join(drug_terms)))
        recs = _records_from_payload(bundle.get("dailymed", {}), "dailymed")
        return recs[:limit]


_MX05_AVAILABLE = False
try:
    from src.medical.knowledge.connector import get_knowledge_connector  # type: ignore[import-not-found]

    _MX05_AVAILABLE = True
except ImportError:
    get_knowledge_connector = None  # type: ignore[assignment,misc]


def resolve_knowledge_connector(fixture_bundle: str | None = None) -> KnowledgeConnector:
    """Prefer MX-05 connector when present; tests use fixture implementation."""
    if _MX05_AVAILABLE and get_knowledge_connector is not None and fixture_bundle is None:
        return get_knowledge_connector()  # type: ignore[return-value]
    return FixtureKnowledgeConnector(bundle_name=fixture_bundle)
