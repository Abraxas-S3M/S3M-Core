"""Knowledge connector port for literature retrieval on MX-05 (MX-35)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Protocol, runtime_checkable

from src.medical.knowledge.module_backend import resolve_knowledge_backend
from src.medical.literature.models import RetrievedRecord

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "literature"
_LITERATURE_SOURCES = ("pubmed", "pubtator3", "pmc_oa", "clinicaltrials_v2")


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
                url=str(raw.get("url", "")),
                licence=str(raw.get("licence", "")),
                retrieved_at=str(raw.get("retrieved_at", "")),
                source_version=str(raw.get("source_version", "")),
                content_sha256=str(raw.get("content_sha256", "")),
            )
        )
    return out


def _fixture_normalize_term(term: str) -> str:
    t = term.strip()
    if not t:
        return t
    low = t.lower()
    if low == "slco1b1":
        return "SLCO1B1"
    if low == "statin":
        return "Hydroxymethylglutaryl-CoA Reductase Inhibitors"
    if low == "berberine":
        return "Berberine"
    return t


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
            t = _fixture_normalize_term(term)
            if t:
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


def _knowledge_record_to_literature(
    rec: Dict[str, Any],
    *,
    source: str,
    ref_prefix: str,
    licence: str,
) -> RetrievedRecord:
    rid = str(rec.get("record_id") or "")
    payload = rec.get("payload") or {}
    abstract = str(payload.get("abstract") or payload.get("raw_xml_excerpt") or rec.get("title") or "")
    mesh_terms: List[str] = []
    if isinstance(payload.get("mesh_terms"), list):
        mesh_terms = [str(x) for x in payload["mesh_terms"]]
    return RetrievedRecord(
        ref_id=f"{ref_prefix}:{rid}",
        source=source,  # type: ignore[arg-type]
        title=str(rec.get("title") or ""),
        abstract=abstract[:4000],
        publication_types=list(payload.get("publication_types") or []),
        mesh_terms=mesh_terms,
        section=str(payload.get("section") or ""),
        url=str(rec.get("url") or ""),
        licence=str(rec.get("licence") or licence),
        retrieved_at=str(rec.get("retrieved_at") or ""),
        source_version=str(rec.get("source_version") or ""),
        content_sha256=str(rec.get("content_sha256") or ""),
    )


class LiveLiteratureKnowledgeConnector:
    """PubMed, PubTator3, PMC OA, ClinicalTrials.gov, DailyMed via KnowledgeService."""

    def __init__(self) -> None:
        from src.medical.knowledge.service import KnowledgeService

        self._service = KnowledgeService()

    def normalize_terms(self, terms: List[str]) -> List[str]:
        normalized: List[str] = []
        for term in terms:
            t = term.strip()
            if not t:
                continue
            pubtator = self._service.search("pubtator3", t)
            entities = (pubtator.get("results") or [{}])[0].get("payload", {}).get("entities")
            if isinstance(entities, list) and entities:
                name = str(entities[0].get("name") or t)
                normalized.append(name)
                continue
            normalized.append(_fixture_normalize_term(t))
        return normalized

    def search_pubmed(self, query: str, *, limit: int = 20) -> List[RetrievedRecord]:
        recs: List[RetrievedRecord] = []
        for source, ref_prefix in (("pubmed", "PMID"), ("pmc_oa", "PMCID")):
            out = self._service.search(source, query)
            licence = str(out.get("licence") or "")
            for row in out.get("results") or []:
                recs.append(
                    _knowledge_record_to_literature(
                        row,
                        source="pubmed" if source == "pubmed" else "pubmed",
                        ref_prefix=ref_prefix,
                        licence=licence,
                    )
                )
                if len(recs) >= limit:
                    return recs[:limit]
        return recs[:limit]

    def search_clinical_trials(self, query: str, *, limit: int = 10) -> List[RetrievedRecord]:
        out = self._service.search("clinicaltrials_v2", query)
        licence = str(out.get("licence") or "")
        recs: List[RetrievedRecord] = []
        for row in out.get("results") or []:
            recs.append(
                _knowledge_record_to_literature(
                    row,
                    source="clinicaltrials",
                    ref_prefix="NCT",
                    licence=licence,
                )
            )
        return recs[:limit]

    def search_dailymed(self, drug_terms: List[str], *, limit: int = 5) -> List[RetrievedRecord]:
        recs: List[RetrievedRecord] = []
        for term in drug_terms:
            if len(recs) >= limit:
                break
            out = self._service.search("dailymed", term)
            licence = str(out.get("licence") or "")
            for row in out.get("results") or []:
                recs.append(
                    _knowledge_record_to_literature(
                        row,
                        source="dailymed",
                        ref_prefix="SetID",
                        licence=licence,
                    )
                )
        return recs[:limit]


def resolve_knowledge_connector(fixture_bundle: str | None = None) -> KnowledgeConnector:
    """Select fixture vs live connector from medx_knowledge_sources.yaml."""
    if fixture_bundle is not None:
        return FixtureKnowledgeConnector(bundle_name=fixture_bundle)
    mode = resolve_knowledge_backend("literature", required_sources=_LITERATURE_SOURCES)
    if mode == "live":
        return LiveLiteratureKnowledgeConnector()
    return FixtureKnowledgeConnector()
