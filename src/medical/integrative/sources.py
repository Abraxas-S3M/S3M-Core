"""Integrative evidence sources — knowledge connector only (no bespoke HTTP)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol


class KnowledgeSearchPort(Protocol):
    def search(self, source: str, query: str) -> Dict[str, Any]:
        raise NotImplementedError


@dataclass
class SourceLink:
    """Metadata pointer for clinician link-out (EMA monographs, LiverTox, etc.)."""

    source_id: str
    display_name: str
    record_id: str
    url: str
    licence_note: str = ""
    link_out_only: bool = False


@dataclass
class IntegrativeSourceBundle:
    """Collected pointers from allowed MEDX knowledge sources."""

    pubmed_refs: List[str] = field(default_factory=list)
    ods_fact_sheet_refs: List[str] = field(default_factory=list)
    dsld_refs: List[str] = field(default_factory=list)
    nccih_summary_refs: List[str] = field(default_factory=list)
    liver_tox_refs: List[str] = field(default_factory=list)
    ema_herbal_monograph_links: List[SourceLink] = field(default_factory=list)
    licensed_integrative_refs: List[str] = field(default_factory=list)
    raw_hits: Dict[str, Any] = field(default_factory=dict)

    def all_source_ids(self) -> List[str]:
        out: List[str] = []
        out.extend(self.pubmed_refs)
        out.extend(self.ods_fact_sheet_refs)
        out.extend(self.dsld_refs)
        out.extend(self.nccih_summary_refs)
        out.extend(self.liver_tox_refs)
        out.extend(self.licensed_integrative_refs)
        out.extend(link.record_id for link in self.ema_herbal_monograph_links)
        return out


# Link-out catalogues not yet on the knowledge allowlist — metadata only until MX vendor hook lands.
_EMA_HERBAL_LINKS: Dict[str, SourceLink] = {
    "echinacea": SourceLink(
        source_id="ema_herbal_monograph",
        display_name="EMA herbal monograph (link-out)",
        record_id="ema:echinacea-purpurea-radix",
        url="https://www.ema.europa.eu/en/medicines/herbal/echinacea-purpurea-radix",
        licence_note="EMA website terms — clinician navigation only",
        link_out_only=True,
    ),
}

_LIVER_TOX_STUB: Dict[str, str] = {
    "kava": "livertox:kava",
    "green tea extract": "livertox:green-tea-extract",
}

_NCCIH_STUB: Dict[str, str] = {
    "ashwagandha": "nccih:ashwagandha",
    "turmeric": "nccih:turmeric",
}


class IntegrativeSourceAggregator:
    """Pull PubMed, NIH ODS/DSLD, and stubbed NCCIH/LiverTox/EMA/licensed DB interfaces."""

    def __init__(self, knowledge: Optional[KnowledgeSearchPort] = None) -> None:
        if knowledge is None:
            from src.medical.knowledge import get_knowledge_service

            knowledge = get_knowledge_service()
        self._knowledge = knowledge

    def gather(self, *, name: str, ingredients: List[str]) -> IntegrativeSourceBundle:
        bundle = IntegrativeSourceBundle()
        query_terms = [name] + ingredients
        query = " ".join(t for t in query_terms if t).strip() or name

        pubmed = self._safe_search("pubmed", query)
        if pubmed.get("results"):
            bundle.pubmed_refs = [_ref_id(r) for r in pubmed["results"][:5]]
        bundle.raw_hits["pubmed"] = pubmed

        dsld = self._safe_search("dsld", query)
        if dsld.get("results"):
            bundle.dsld_refs = [_ref_id(r) for r in dsld["results"][:3]]
        bundle.raw_hits["dsld"] = dsld

        # ODS fact sheets surfaced via MedlinePlus Connect for supplement labels.
        mpl = self._safe_search("medlineplus_connect", query)
        if mpl.get("results"):
            bundle.ods_fact_sheet_refs = [_ref_id(r) for r in mpl["results"][:2]]
        bundle.raw_hits["medlineplus_connect"] = mpl

        lowered = name.lower()
        for key, ref in _NCCIH_STUB.items():
            if key in lowered or any(key in ing.lower() for ing in ingredients):
                bundle.nccih_summary_refs.append(ref)
        for key, ref in _LIVER_TOX_STUB.items():
            if key in lowered or any(key in ing.lower() for ing in ingredients):
                bundle.liver_tox_refs.append(ref)
        for key, link in _EMA_HERBAL_LINKS.items():
            if key in lowered:
                bundle.ema_herbal_monograph_links.append(link)

        bundle.licensed_integrative_refs.append("licensed_integrative:vendor_tbd_stub")
        return bundle

    def _safe_search(self, source: str, query: str) -> Dict[str, Any]:
        try:
            return self._knowledge.search(source, query)
        except (KeyError, ValueError, RuntimeError):
            return {"source": source, "query": query, "results": []}


def _ref_id(result: Any) -> str:
    if isinstance(result, dict):
        return str(result.get("record_id") or result.get("ref_id") or result.get("id") or "unknown")
    return str(result)


class FakeKnowledgeSearch:
    """Test double returning fixture-shaped search payloads (no network)."""

    def __init__(self, responses: Optional[Dict[str, Dict[str, Any]]] = None) -> None:
        self._responses = responses or {}
        self.calls: List[tuple[str, str]] = []

    def search(self, source: str, query: str) -> Dict[str, Any]:
        self.calls.append((source, query))
        return self._responses.get(
            source,
            {"source": source, "query": query, "results": [{"record_id": f"{source}:fixture-1"}]},
        )
