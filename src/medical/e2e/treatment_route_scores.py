"""Treatment Route Scores for journey B — R3-style ordering from interaction + evidence certainty."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Sequence

from fixtures.medical.interactions.r2_knowledge_fixture import R2_KNOWLEDGE
from src.medical.precision.evidence_certainty import EvidenceBody, grade
from src.medical.precision.interaction_graph import screen

_SEVERITY_RANK = {
    "none": 0,
    "minor": 1,
    "caution": 2,
    "major": 3,
    "contraindicated": 4,
}

# R3 reference ordering: with SLCO1B1 decreased function, rosuvastatin outranks simvastatin.
_R3_STATIN_ROUTES = ("rosuvastatin", "atorvastatin", "simvastatin")

_STATIN_EVIDENCE: Dict[str, EvidenceBody] = {
    "rosuvastatin": EvidenceBody(design="systematic_review_rct", total_participants=1200),
    "atorvastatin": EvidenceBody(design="systematic_review_rct", total_participants=900),
    "simvastatin": EvidenceBody(design="rct", total_participants=600, high_risk_of_bias_fraction=0.2),
}


@dataclass(frozen=True)
class TreatmentRouteScore:
    route_id: str
    composite_score: float
    interaction_severity: str
    evidence_certainty: str
    draft_notice: str


def _interaction_penalty(severity: str) -> float:
    return float(_SEVERITY_RANK.get(severity, 2))


def score_treatment_routes(
    *,
    routes: Sequence[str],
    co_medications: Sequence[str],
    phenotypes: Mapping[str, str],
) -> List[TreatmentRouteScore]:
    """Lower composite_score is better (fewer interaction penalties)."""
    kw = {
        "knowledge": R2_KNOWLEDGE,
        "source_id": "e2e_fixture",
        "source_version": "r3",
        "evidence_pointer": "fixtures/medical/interactions/r2_knowledge_fixture.py",
    }
    scored: List[TreatmentRouteScore] = []
    for route in routes:
        items = list(co_medications) + [route]
        rep = screen(items, dict(phenotypes), **kw)
        body = _STATIN_EVIDENCE.get(route, EvidenceBody(design="cohort", total_participants=200))
        certainty = grade(body)
        certainty_bonus = float(certainty.certainty.value) * 0.1
        composite = _interaction_penalty(rep.max_severity) - certainty_bonus
        scored.append(
            TreatmentRouteScore(
                route_id=route,
                composite_score=round(composite, 4),
                interaction_severity=rep.max_severity,
                evidence_certainty=certainty.label,
                draft_notice="DRAFT — clinician review required",
            )
        )
    scored.sort(key=lambda s: (s.composite_score, s.route_id))
    return scored


def assert_r3_statin_ordering(phenotypes: Mapping[str, str]) -> bool:
    """True when rosuvastatin ranks above simvastatin (matches R3 interaction example)."""
    rows = score_treatment_routes(
        routes=_R3_STATIN_ROUTES,
        co_medications=["metformin", "berberine"],
        phenotypes=phenotypes,
    )
    order = [r.route_id for r in rows]
    return order.index("rosuvastatin") < order.index("simvastatin")


def best_route_label(scores: List[TreatmentRouteScore]) -> str:
    if not scores:
        return ""
    top = scores[0]
    return f"{top.route_id} ({top.evidence_certainty} certainty, {top.interaction_severity} interactions)"
