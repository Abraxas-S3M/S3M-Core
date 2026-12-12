"""Stable evidence references and citation tokens for gateway alignment."""

from __future__ import annotations

import re

_REF_KIND_MAP = {
    "pubmed": "PMID",
    "clinicaltrials_v2": "NCT",
    "dailymed": "SetID",
}

_STABLE_REF_RE = re.compile(r"^(?P<source>[a-z0-9_]+):(?P<id>[A-Za-z0-9._-]+)$")


def stable_ref(source_id: str, record_id: str) -> str:
    sid = source_id.strip().lower()
    rid = record_id.strip()
    return f"{sid}:{rid}"


def citation_ref_from_stable(ref: str) -> str:
    """Map ``source_id:record_id`` to literature citation tokens when possible."""
    match = _STABLE_REF_RE.match(ref.strip())
    if not match:
        return ref
    kind = _REF_KIND_MAP.get(match.group("source"))
    if kind:
        return f"{kind}:{match.group('id')}"
    return ref


def citation_refs_for_pack(refs: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in refs:
        converted = citation_ref_from_stable(raw)
        if converted not in seen:
            seen.add(converted)
            out.append(converted)
    return out
