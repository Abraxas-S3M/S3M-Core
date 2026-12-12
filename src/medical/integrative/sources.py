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
    integrative_knowledge_refs: Dict[str, List[str]] = field(default_factory=dict)
    knowledge_tiers: List[str] = field(default_factory=list)
    dhara_link_out: Optional[SourceLink] = None
    ema_regulatory_status: Optional[str] = None
    ema_regulatory_summary: str = ""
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
        for refs in self.integrative_knowledge_refs.values():
            out.extend(refs)
        if self.dhara_link_out:
            out.append(self.dhara_link_out.record_id)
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
    """Pull platform knowledge connectors plus tiered integrative knowledge store (MX-50)."""

    def __init__(
        self,
        knowledge: Optional[KnowledgeSearchPort] = None,
        integrative_knowledge: Any = None,
    ) -> None:
        if knowledge is None:
            from src.medical.knowledge import get_knowledge_service

            knowledge = get_knowledge_service()
        self._knowledge = knowledge
        if integrative_knowledge is None:
            from src.medical.integrative.knowledge import get_integrative_knowledge_service

            integrative_knowledge = get_integrative_knowledge_service()
        self._integrative = integrative_knowledge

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

        europe = self._safe_search("pubmed", f"{query} Ayurveda integrative")
        bundle.raw_hits["europe_pmc_placeholder"] = europe

        ik_refs: Dict[str, List[str]] = {}
        tier_set: set[str] = set()
        for term in query_terms:
            if not term:
                continue
            partial = self._integrative.source_summary(term)
            for sid, ids in partial.items():
                bucket = ik_refs.setdefault(sid, [])
                for rid in ids:
                    if rid not in bucket:
                        bucket.append(rid)
            tier_set.update(self._integrative.tiers_present(term))
        bundle.integrative_knowledge_refs = ik_refs
        bundle.knowledge_tiers = sorted(tier_set)

        ods_local = ik_refs.get("nih_ods_factsheets") or []
        bundle.ods_fact_sheet_refs.extend(ods_local)
        nccih_local = ik_refs.get("nccih_herbs_at_a_glance") or []
        bundle.nccih_summary_refs.extend(nccih_local)

        ema = self._integrative.ema_status_for(name)
        if ema:
            bundle.ema_regulatory_status = ema.status
            bundle.ema_regulatory_summary = ema.summary
            bundle.ema_herbal_monograph_links.append(
                SourceLink(
                    source_id="ema_hmpc",
                    display_name="EMA HMPC herbal monograph",
                    record_id=ema.monograph_id,
                    url=ema.url,
                    licence_note=ema.provenance.licence,
                    link_out_only=False,
                )
            )

        from src.medical.integrative.knowledge.linkouts import dhara_link_for_botanical

        dhara = dhara_link_for_botanical(name, self._integrative.config)
        if dhara:
            bundle.dhara_link_out = SourceLink(
                source_id=dhara.source_id,
                display_name="DHARA Ayurveda research index (link-out)",
                record_id=dhara.record_id,
                url=dhara.url,
                licence_note=dhara.licence,
                link_out_only=True,
            )

        lowered = name.lower()
        for key, ref in _NCCIH_STUB.items():
            if key in lowered or any(key in ing.lower() for ing in ingredients):
                if ref not in bundle.nccih_summary_refs:
                    bundle.nccih_summary_refs.append(ref)
        for key, ref in _LIVER_TOX_STUB.items():
            if key in lowered or any(key in ing.lower() for ing in ingredients):
                bundle.liver_tox_refs.append(ref)
        for key, link in _EMA_HERBAL_LINKS.items():
            if key in lowered and not bundle.ema_herbal_monograph_links:
                bundle.ema_herbal_monograph_links.append(link)

        if ik_refs.get("natural_medicines"):
            bundle.licensed_integrative_refs.extend(ik_refs["natural_medicines"])
        elif not bundle.licensed_integrative_refs:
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
