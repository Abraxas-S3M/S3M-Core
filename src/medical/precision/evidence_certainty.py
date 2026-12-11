# ruff: noqa: E702
"""R1 — Automated GRADE-style evidence certainty grader (reference implementation).

Domain-neutral: the same rules grade pharmaceutical, nutritional, botanical,
Ayurvedic, functional and mind-body evidence. Traditional use is recorded
separately and never raises certainty.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import List, Optional


class Certainty(IntEnum):
    VERY_LOW = 1
    LOW = 2
    MODERATE = 3
    HIGH = 4


RCT_DESIGNS = {"systematic_review_rct", "meta_analysis_rct", "rct"}
OBS_DESIGNS = {"systematic_review_observational", "cohort", "case_control", "cross_sectional"}
WEAK_DESIGNS = {"case_series", "case_report", "mechanistic", "in_vitro", "animal", "expert_opinion"}


@dataclass
class EvidenceBody:
    """Summary of the best available body of evidence for one route + outcome."""
    design: str
    total_participants: int = 0
    n_studies: int = 1
    high_risk_of_bias_fraction: float = 0.0   # share of weight from high-RoB studies
    i_squared: Optional[float] = None          # heterogeneity, 0-100
    ci_crosses_null: bool = False              # imprecision signal
    population_match: float = 1.0              # 0-1 overlap with patient's population
    publication_bias_suspected: bool = False
    large_effect: bool = False                 # e.g. RR > 2 or < 0.5 (observational upgrade)
    dose_response: bool = False
    traditional_use_documented: bool = False


@dataclass
class CertaintyResult:
    certainty: Certainty
    reasons: List[str] = field(default_factory=list)
    traditional_use: bool = False

    @property
    def label(self) -> str:
        return self.certainty.name.lower()


def grade(body: EvidenceBody) -> CertaintyResult:
    reasons: List[str] = []
    d = body.design
    if d in RCT_DESIGNS:
        level, reasons = 4, ["start high: randomized evidence"]
    elif d in OBS_DESIGNS:
        level, reasons = 2, ["start low: observational evidence"]
    elif d in WEAK_DESIGNS:
        return CertaintyResult(Certainty.VERY_LOW, [f"very low: {d} evidence only"], body.traditional_use_documented)
    else:
        raise ValueError(f"unknown design {d!r}")

    # Downgrades (max one level each, as in GRADE).
    if body.high_risk_of_bias_fraction >= 0.5:
        level -= 1; reasons.append("downgrade: risk of bias (>=50% weight from high-RoB studies)")
    if body.i_squared is not None and body.i_squared >= 75 and body.n_studies > 1:
        level -= 1; reasons.append(f"downgrade: inconsistency (I²={body.i_squared:.0f}%)")
    if body.ci_crosses_null or body.total_participants < 400:
        level -= 1; reasons.append("downgrade: imprecision (CI crosses no-effect or <400 participants)")
    if body.population_match < 0.6:
        level -= 1; reasons.append(f"downgrade: indirectness (population match {body.population_match:.2f})")
    if body.publication_bias_suspected:
        level -= 1; reasons.append("downgrade: publication bias suspected")

    # Upgrades only for observational bodies without serious downgrades.
    if d in OBS_DESIGNS and level == 2:
        if body.large_effect:
            level += 1; reasons.append("upgrade: large effect")
        if body.dose_response and level < 4:
            level += 1; reasons.append("upgrade: dose-response gradient")

    level = max(1, min(4, level))
    if body.traditional_use_documented:
        reasons.append("note: traditional use documented (recorded separately; does not raise certainty)")
    return CertaintyResult(Certainty(level), reasons, body.traditional_use_documented)
