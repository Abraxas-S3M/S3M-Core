"""R4 — Personalized Diagnostic Profile: Bayesian diagnostic confidence + next-best-test (reference).

Each candidate diagnosis starts from a (personalized) pre-test probability. Findings
update it through likelihood ratios in log-odds space (assumes conditional
independence — flagged in the output). Candidates are normalised as a
differential with an explicit 'other / not listed' remainder so probabilities never
claim more certainty than the list deserves. The next-best test maximises expected
reduction in entropy across the differential.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple


@dataclass
class Candidate:
    dx_id: str
    pretest: float                                 # 0-1, from prevalence x personal risk modifiers
    lr: Dict[str, Tuple[float, float]] = field(default_factory=dict)  # finding -> (LR+, LR-)


@dataclass
class DxResult:
    dx_id: str
    probability: float
    contributions: List[str]


def _logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def posterior(c: Candidate, findings: Mapping[str, Optional[bool]]) -> Tuple[float, List[str]]:
    lo = _logit(c.pretest)
    notes = []
    for f, present in findings.items():
        if present is None or f not in c.lr:
            continue
        lr_pos, lr_neg = c.lr[f]
        lr = lr_pos if present else lr_neg
        lo += math.log(lr)
        notes.append(f"{f}={'+' if present else '-'} (LR {lr:g})")
    return _sigmoid(lo), notes


def differential(cands: List[Candidate], findings: Mapping[str, Optional[bool]], other_mass: float = 0.1) -> List[DxResult]:
    """Normalise posteriors to share (1 - other_mass); keep explicit remainder."""
    raw = [(c, *posterior(c, findings)) for c in cands]
    total = sum(p for _, p, _ in raw) or 1.0
    scale = (1 - other_mass) / total if total > (1 - other_mass) else 1.0
    out = [DxResult(c.dx_id, p * scale, n) for c, p, n in raw]
    out.sort(key=lambda r: -r.probability)
    rem = max(0.0, 1 - sum(r.probability for r in out))
    out.append(DxResult("other_or_not_listed", rem, ["explicit remainder"]))
    return out


def _entropy(ps: List[float]) -> float:
    return -sum(p * math.log2(p) for p in ps if p > 0)


def next_best_test(cands: List[Candidate], findings: Mapping[str, Optional[bool]], tests: List[str]) -> List[Tuple[str, float]]:
    """Expected information gain (bits) for each not-yet-known test."""
    base = differential(cands, findings)
    h0 = _entropy([r.probability for r in base])
    probs = {r.dx_id: r.probability for r in base}
    gains = []
    for t in tests:
        if findings.get(t) is not None:
            continue
        # P(test positive) = sum_dx P(dx) * sensitivity_dx, with sensitivity derived from LRs
        p_pos = 0.0
        for c in cands:
            if t in c.lr:
                lr_pos, lr_neg = c.lr[t]
                # sens/spec from LR pair: LR+ = sens/(1-spec), LR- = (1-sens)/spec
                spec = (lr_pos - 1) / (lr_pos - lr_neg) if lr_pos != lr_neg else 0.5
                sens = lr_pos * (1 - spec)
                p_pos += probs[c.dx_id] * min(max(sens, 0), 1)
            else:
                p_pos += probs[c.dx_id] * 0.5
        p_pos += probs["other_or_not_listed"] * 0.5
        p_pos = min(max(p_pos, 1e-6), 1 - 1e-6)
        h_pos = _entropy([r.probability for r in differential(cands, {**findings, t: True})])
        h_neg = _entropy([r.probability for r in differential(cands, {**findings, t: False})])
        gains.append((t, round(h0 - (p_pos * h_pos + (1 - p_pos) * h_neg), 4)))
    return sorted(gains, key=lambda g: -g[1])
