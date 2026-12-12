"""Fan-out evidence retrieval across MEDX knowledge connectors."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Protocol, runtime_checkable

from src.medical.grounding.config import GroundingConfig, load_grounding_config
from src.medical.grounding.models import DRAFT_NOTICE, EvidenceItem, EvidencePack, GroundingContext
from src.medical.grounding.refs import citation_ref_from_stable, stable_ref
from src.medical.grounding.terminology import StubTerminologyExpander, TerminologyExpansionPort
from src.medical.literature.appraise import appraise_records
from src.medical.literature.models import RetrievedRecord

_YEAR_RE = re.compile(r"(19|20)\d{2}")


@runtime_checkable
class KnowledgeSearchPort(Protocol):
    def search(self, source: str, query: str) -> Dict[str, object]:
        ...


class EvidenceRetriever:
    def __init__(
        self,
        *,
        knowledge: Optional[KnowledgeSearchPort] = None,
        terminology: Optional[TerminologyExpansionPort] = None,
        config: Optional[GroundingConfig] = None,
    ) -> None:
        if knowledge is None:
            from src.medical.knowledge import get_knowledge_service

            knowledge = get_knowledge_service()
        self._knowledge = knowledge
        self._terminology = terminology or StubTerminologyExpander()
        self._cfg = config or load_grounding_config()

    def retrieve(
        self,
        question: str,
        context: GroundingContext | None = None,
        domains: List[str] | None = None,
    ) -> EvidencePack:
        ctx = context or GroundingContext()
        domain_list = list(domains or ["literature", "drugs", "trials"])
        planned = self._terminology.planned_queries(question, ctx, domains=domain_list)
        candidates: List[EvidenceItem] = []
        for domain in domain_list:
            query = planned.get(domain, question.strip())
            for source_id in self._cfg.domain_sources.get(domain, ()):
                if source_id in self._cfg.pending_sources:
                    continue
                try:
                    hits = self._search_source(source_id, query)
                except KeyError:
                    continue
                for item in hits[: self._cfg.max_items_per_source]:
                    candidates.append(item)

        ranked = self._rank_and_dedupe(candidates)
        capped = ranked[: self._cfg.max_pack_size]
        return EvidencePack(
            question=question.strip(),
            planned_queries=planned,
            domains=domain_list,
            items=capped,
            draft_notice=DRAFT_NOTICE,
        )

    def _search_source(self, source_id: str, query: str) -> List[EvidenceItem]:
        out = self._knowledge.search(source_id, query)
        results = out.get("results") if isinstance(out, dict) else None
        if not isinstance(results, list):
            return []
        licence = str(out.get("licence") or "")
        items: List[EvidenceItem] = []
        for raw in results:
            if not isinstance(raw, dict):
                continue
            record_id = str(raw.get("record_id") or "")
            if not record_id:
                continue
            ref = stable_ref(source_id, record_id)
            snippet = _snippet_from_record(raw)
            tier = self._cfg.source_tiers.get(source_id, 5)
            year = _year_from_record(raw)
            certainty = "unknown"
            if source_id in ("pubmed", "pmc_oa"):
                certainty = self._literature_certainty(source_id, raw, query=query)
            items.append(
                EvidenceItem(
                    ref=ref,
                    citation_ref=citation_ref_from_stable(ref),
                    source_id=source_id,
                    record_id=record_id,
                    snippet=snippet,
                    tier=tier,
                    licence=licence or str(raw.get("licence") or ""),
                    content_sha256=str(raw.get("content_sha256") or ""),
                    certainty=certainty,
                    recency_year=year,
                    url=str(raw.get("url") or ""),
                )
            )
        return items

    def _literature_certainty(self, source_id: str, raw: dict, *, query: str) -> str:
        payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}
        title = str(raw.get("title") or payload.get("title") or "")
        abstract = str(payload.get("abstract") or payload.get("raw_xml_excerpt") or "")
        pub_types: List[str] = []
        if isinstance(payload.get("publication_types"), list):
            pub_types = [str(p) for p in payload["publication_types"]]
        rec = RetrievedRecord(
            ref_id=citation_ref_from_stable(stable_ref(source_id, str(raw.get("record_id")))),
            source="pubmed" if source_id == "pubmed" else "pubmed",
            title=title,
            abstract=abstract,
            publication_types=pub_types,
            mesh_terms=[],
            url=str(raw.get("url") or ""),
            licence=str(raw.get("licence") or ""),
            retrieved_at=str(raw.get("retrieved_at") or ""),
            source_version=str(raw.get("source_version") or ""),
            content_sha256=str(raw.get("content_sha256") or ""),
        )
        retrieved_at = datetime.now(timezone.utc).isoformat()
        summaries = appraise_records(
            [rec],
            route=query[:128],
            outcome="clinical outcome",
            population="synthetic cohort",
            retrieved_at=retrieved_at,
        )
        return summaries[0].certainty if summaries else "unknown"

    def _rank_and_dedupe(self, items: List[EvidenceItem]) -> List[EvidenceItem]:
        seen: set[str] = set()
        unique: List[EvidenceItem] = []
        for item in items:
            if item.ref in seen:
                continue
            seen.add(item.ref)
            unique.append(item)

        def sort_key(item: EvidenceItem) -> tuple:
            year = item.recency_year or 0
            certainty_rank = _certainty_rank(item.certainty)
            return (item.tier, -year, -certainty_rank)

        return sorted(unique, key=sort_key)


def _snippet_from_record(raw: dict) -> str:
    title = str(raw.get("title") or "").strip()
    payload = raw.get("payload")
    body = ""
    if isinstance(payload, dict):
        body = str(
            payload.get("abstract")
            or payload.get("summary")
            or payload.get("indications_and_usage")
            or payload.get("description")
            or ""
        ).strip()
    snippet = title
    if body:
        snippet = f"{title}. {body[:480]}".strip()
    return snippet[:512] if snippet else title[:512]


def _year_from_record(raw: dict) -> Optional[int]:
    version = str(raw.get("source_version") or "")
    match = _YEAR_RE.search(version)
    if match:
        return int(match.group(0))
    payload = raw.get("payload")
    if isinstance(payload, dict):
        for key in ("year", "effective_time", "published"):
            val = payload.get(key)
            if val:
                m = _YEAR_RE.search(str(val))
                if m:
                    return int(m.group(0))
    return None


def _certainty_rank(label: str) -> int:
    order = {"high": 4, "moderate": 3, "low": 2, "very_low": 1, "unknown": 0}
    return order.get(label.lower().replace(" ", "_"), 0)
