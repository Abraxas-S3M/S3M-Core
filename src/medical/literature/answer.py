"""Assemble citation-bound literature answers from retrieved records only."""

from __future__ import annotations

from typing import List, Set, Tuple

from src.medical.literature.citations import filter_sentences_by_citations
from src.medical.literature.models import DRAFT_NOTICE, EvidenceSummary, RetrievedRecord


def _allowed_refs(records: List[RetrievedRecord]) -> Set[str]:
    return {rec.ref_id for rec in records if rec.ref_id}


def draft_sentences_from_records(records: List[RetrievedRecord], summaries: List[EvidenceSummary]) -> str:
    """Deterministic sentence builder — every sentence cites an in-set ref."""
    certainty_by_pmid = {p: s.certainty for s in summaries for p in s.pmids}
    parts: List[str] = []
    for rec in records:
        certainty = certainty_by_pmid.get(rec.ref_id, "unknown")
        snippet = (rec.abstract or rec.title or "").split(".")[0].strip()
        if not snippet:
            snippet = "Synthetic abstract unavailable"
        parts.append(f"{snippet} ({rec.ref_id}; certainty {certainty}).")
    return " ".join(parts)


def assemble_answer(
    records: List[RetrievedRecord],
    summaries: List[EvidenceSummary],
    *,
    draft_text: str | None = None,
) -> Tuple[str, List[str]]:
    allowed = _allowed_refs(records)
    raw = draft_text if draft_text is not None else draft_sentences_from_records(records, summaries)
    filtered, cites = filter_sentences_by_citations(raw, allowed)
    if not filtered:
        filtered = ""
    header = f"{DRAFT_NOTICE}: "
    if filtered:
        return header + filtered, cites
    return header + "No citation-verified statements available from the retrieval set.", cites
