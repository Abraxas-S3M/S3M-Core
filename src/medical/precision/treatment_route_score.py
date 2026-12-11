# ruff: noqa: E702
"""R3 — MEDX Precision Treatment Score / Treatment Route Score Engine (reference).

Order of operations (never reorder):
  1. Hard safety gates  -> DO_NOT_USE / HOLD (no numeric score)
  2. Dimension scores in [0, 1]
  3. Weighted geometric mean (a weak dimension cannot be hidden by strong ones)
  4. Evidence-certainty ceiling (unproven routes cannot rank as top options)
  5. Confidence interval from data completeness and evidence consistency
  6. Role label and explanation with what-would-change-the-score
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .evidence_certainty import Certainty
from .interaction_graph import InteractionReport

DEFAULT_WEIGHTS = {"evidence": 0.30, "safety": 0.25, "fit": 0.20, "benefit": 0.15, "feasibility": 0.10}
CEILING = {Certainty.HIGH: 100, Certainty.MODERATE: 85, Certainty.LOW: 60, Certainty.VERY_LOW: 40}
TRADITIONAL_ONLY_CEILING = 25
EVIDENCE_DIM = {Certainty.HIGH: 1.0, Certainty.MODERATE: 0.8, Certainty.LOW: 0.55, Certainty.VERY_LOW: 0.3}
SAFETY_DIM = {"info": 1.0, "caution": 0.75, "major": 0.45}
ROLES = {"primary", "adjunct", "foundation", "research_only"}


@dataclass
class RouteInput:
    route_id: str
    label: str
    domain: str                       # pharmaceutical | nutrition | botanical | ayurvedic | functional | mind_body | nutraceutical
    role: str                         # primary | adjunct | foundation | research_only
    certainty: Certainty
    traditional_use_only: bool = False
    interactions: InteractionReport = field(default_factory=InteractionReport)
    contraindicated: bool = False     # condition / pregnancy / organ-function hard stop
    product_quality_verified: Optional[bool] = None  # None = not a manufactured product
    personal_fit: float = 0.7         # 0-1: genotype/phenotype/comorbidity/population applicability
    expected_benefit: float = 0.5     # 0-1: effect size mapped to patient-important outcome
    feasibility: float = 0.7          # 0-1: preference, culture, cost, access, burden
    data_completeness: float = 0.8    # 0-1: share of required inputs present
    evidence_consistency: float = 0.8 # 0-1
    pending_inputs: List[str] = field(default_factory=list)


@dataclass
class RouteScore:
    route_id: str
    label: str
    status: str                       # scored | DO_NOT_USE | HOLD
    score: Optional[int] = None
    ci: Optional[tuple] = None
    role: str = ""
    ceiling: Optional[int] = None
    capped: bool = False
    dimensions: Dict[str, float] = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)
    would_change: List[str] = field(default_factory=list)


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, float(x)))


def score_route(r: RouteInput, weights: Dict[str, float] | None = None) -> RouteScore:
    if r.role not in ROLES:
        raise ValueError(f"role must be one of {sorted(ROLES)}")
    w = dict(DEFAULT_WEIGHTS if weights is None else weights)
    if abs(sum(w.values()) - 1.0) > 1e-6:
        raise ValueError("weights must sum to 1.0")
    out = RouteScore(r.route_id, r.label, "scored", role=r.role)

    # 1. Gates
    sev = r.interactions.max_severity
    if r.contraindicated:
        out.status = "DO_NOT_USE"; out.reasons.append("hard stop: contraindicated for this patient")
        return out
    if sev == "contraindicated":
        out.status = "DO_NOT_USE"
        out.reasons += [f.message for f in r.interactions.findings if f.severity == "contraindicated"]
        return out
    if r.product_quality_verified is False:
        out.status = "HOLD"; out.reasons.append("hold: product quality / contamination testing not verified")
        out.would_change.append("third-party certificate of analysis (heavy metals, identity, adulterants)")
        return out
    if r.role == "research_only":
        out.status = "HOLD"; out.reasons.append("research-only route: not scored for patient care")
        return out

    # 2. Dimensions
    dims = {
        "evidence": EVIDENCE_DIM[r.certainty],
        "safety": SAFETY_DIM[sev],
        "fit": _clamp01(r.personal_fit),
        "benefit": _clamp01(r.expected_benefit),
        "feasibility": _clamp01(r.feasibility),
    }
    out.dimensions = {k: round(v, 3) for k, v in dims.items()}

    # 3. Weighted geometric mean (floor avoids log(0))
    raw = 100.0 * math.exp(sum(w[k] * math.log(max(dims[k], 1e-3)) for k in w))

    # 4. Ceiling
    ceiling = TRADITIONAL_ONLY_CEILING if r.traditional_use_only else CEILING[r.certainty]
    out.ceiling = ceiling
    if raw > ceiling:
        out.capped = True
        out.reasons.append(f"capped at {ceiling}: evidence certainty {r.certainty.name.lower()}"
                           + (" (traditional use only)" if r.traditional_use_only else ""))
    final = min(raw, ceiling)
    out.score = int(round(final))

    # 5. Confidence interval
    half = 5 + 25 * (1 - _clamp01(r.data_completeness)) + 15 * (1 - _clamp01(r.evidence_consistency))
    out.ci = (max(0, int(round(final - half))), min(ceiling, int(round(final + half))))

    # 6. Explanation
    if sev in ("caution", "major"):
        out.reasons += [f"{f.severity}: {f.message}" for f in r.interactions.findings if f.severity in ("caution", "major")]
    weakest = min(dims, key=dims.get)
    out.reasons.append(f"weakest dimension: {weakest} ({dims[weakest]:.2f})")
    out.would_change += [f"pending: {p}" for p in r.pending_inputs]
    if r.certainty < Certainty.HIGH:
        out.would_change.append("higher-certainty trial evidence in a matching population")
    return out


def rank(routes: List[RouteInput], weights: Dict[str, float] | None = None) -> List[RouteScore]:
    scored = [score_route(r, weights) for r in routes]
    order = {"scored": 0, "HOLD": 1, "DO_NOT_USE": 2}
    return sorted(scored, key=lambda s: (order[s.status], -(s.score or 0)))
