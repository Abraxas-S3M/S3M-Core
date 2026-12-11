"""Build literature queries from a Personal Health Signature and retrieve records."""

from __future__ import annotations

from typing import List, Tuple

from src.medical.literature.knowledge_port import KnowledgeConnector
from src.medical.literature.models import PersonalHealthSignature, RetrievedRecord


def build_search_terms(phs: PersonalHealthSignature) -> List[str]:
    terms: List[str] = []
    terms.extend(phs.conditions)
    terms.extend(phs.genotype)
    terms.extend(phs.medications)
    terms.extend(phs.supplements)
    if phs.outcome_focus:
        terms.append(phs.outcome_focus)
    return [t.strip() for t in terms if t and t.strip()]


def build_pubmed_query(phs: PersonalHealthSignature, normalized_terms: List[str]) -> str:
    joined = " AND ".join(normalized_terms[:8]) if normalized_terms else "synthetic cohort"
    if phs.outcome_focus:
        joined = f"({joined}) AND ({phs.outcome_focus})"
    return joined


def retrieve_literature(
    phs: PersonalHealthSignature,
    connector: KnowledgeConnector,
) -> Tuple[str, List[RetrievedRecord]]:
    raw_terms = build_search_terms(phs)
    normalized = connector.normalize_terms(raw_terms)
    query = build_pubmed_query(phs, normalized)

    records: List[RetrievedRecord] = []
    records.extend(connector.search_pubmed(query))
    records.extend(connector.search_clinical_trials(query))
    drug_terms = phs.medications + phs.supplements or normalized[:3]
    records.extend(connector.search_dailymed(drug_terms))

    # Deduplicate by ref_id while preserving order.
    seen: set[str] = set()
    unique: List[RetrievedRecord] = []
    for rec in records:
        if rec.ref_id in seen:
            continue
        seen.add(rec.ref_id)
        unique.append(rec)
    return query, unique
