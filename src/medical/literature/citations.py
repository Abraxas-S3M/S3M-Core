"""Citation validation aligned with model gateway fail-closed semantics."""

from __future__ import annotations

import re
from typing import List, Set, Tuple

_REF_RE = re.compile(
    r"\b(?P<kind>PMID|NCT|SetID):(?P<id>[A-Za-z0-9-]+)\b",
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def extract_citation_refs(text: str) -> Set[str]:
    return {f"{m.group('kind')}:{m.group('id')}" for m in _REF_RE.finditer(text)}


def citations_subset_valid(text: str, allowed_refs: Set[str]) -> bool:
    """True when every cited ref in text is present in the retrieval set."""
    cited = extract_citation_refs(text)
    if not cited:
        return False
    return cited.issubset(allowed_refs)


def filter_sentences_by_citations(text: str, allowed_refs: Set[str]) -> Tuple[str, List[str]]:
    """Drop sentences that cite refs outside the allowed retrieval set."""
    kept: List[str] = []
    used_refs: Set[str] = set()
    for sentence in _SENTENCE_SPLIT.split(text.strip()):
        s = sentence.strip()
        if not s:
            continue
        refs = extract_citation_refs(s)
        if not refs:
            continue
        if refs.issubset(allowed_refs):
            kept.append(s)
            used_refs |= refs
    return " ".join(kept), sorted(used_refs)
