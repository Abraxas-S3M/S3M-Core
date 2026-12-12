"""Terminology expansion port — MX-48 TerminologyService replaces the stub when merged."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Protocol, runtime_checkable

from src.medical.grounding.models import GroundingContext

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9+/.-]{1,48}")

# Lightweight synonym hints until MX-48 MeSH/RxNorm/HPO expansion lands.
_MESH_HINTS: Dict[str, str] = {
    "statin": "Hydroxymethylglutaryl-CoA Reductase Inhibitors",
    "metformin": "Metformin",
    "berberine": "Berberine",
    "slco1b1": "SLCO1B1 protein, human",
}

_RXNORM_HINTS: Dict[str, str] = {
    "statin": "atorvastatin",
    "asa": "aspirin",
}


@runtime_checkable
class TerminologyExpansionPort(Protocol):
    def planned_queries(
        self,
        question: str,
        context: GroundingContext,
        *,
        domains: List[str],
    ) -> Dict[str, str]:
        """Return one search string per domain key."""


@dataclass
class StubTerminologyExpander:
    """Passthrough token expansion — does not call external terminology APIs."""

    def planned_queries(
        self,
        question: str,
        context: GroundingContext,
        *,
        domains: List[str],
    ) -> Dict[str, str]:
        tokens = _tokenize(question)
        tokens.extend(context.conditions)
        tokens.extend(context.medications)
        tokens.extend(context.supplements)
        tokens.extend(context.genotype)
        uniq: List[str] = []
        seen: set[str] = set()
        for tok in tokens:
            low = tok.lower()
            if low in seen:
                continue
            seen.add(low)
            uniq.append(tok)

        literature_terms = [_mesh_hint(t) for t in uniq]
        drug_terms = [_rxnorm_hint(t) for t in uniq if t in context.medications or _looks_drug(t)]
        out: Dict[str, str] = {}
        if "literature" in domains:
            out["literature"] = " ".join(literature_terms[:8]) or question.strip()
        if "trials" in domains:
            out["trials"] = out.get("literature", question.strip())
        if "drugs" in domains:
            base = drug_terms or context.medications or uniq[:3]
            out["drugs"] = " ".join(base) if base else question.strip()
        if "supplements" in domains:
            out["supplements"] = " ".join(context.supplements or [t for t in uniq if _looks_supplement(t)]) or question
        if "genomics" in domains:
            genes = context.genotype or [t for t in uniq if t.isupper() and len(t) <= 12]
            out["genomics"] = " ".join(genes) if genes else question.strip()
        return out


def _tokenize(text: str) -> List[str]:
    return [m.group(0) for m in _TOKEN_RE.finditer(text)]


def _mesh_hint(term: str) -> str:
    return _MESH_HINTS.get(term.lower(), term)


def _rxnorm_hint(term: str) -> str:
    return _RXNORM_HINTS.get(term.lower(), term)


def _looks_drug(term: str) -> bool:
    low = term.lower()
    return low.endswith("mab") or low.endswith("cin") or low in {"metformin", "lisinopril", "warfarin"}


def _looks_supplement(term: str) -> bool:
    return term.lower() in {"berberine", "turmeric", "ashwagandha", "omega-3"}
