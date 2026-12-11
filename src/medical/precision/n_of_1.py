"""R6 — N-of-1 personal treatment response (reference).

Normal-normal Bayesian update of a patient's own effect for a route, from paired
before/after measurements (e.g. home systolic BP). The prior is the population
effect from the evidence layer; the posterior feeds 'personal fit' in the
Treatment Route Score and the outcome learning loop.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Sequence


@dataclass
class ResponseEstimate:
    mean: float
    sd: float
    n_pairs: int
    prob_benefit: float           # P(effect in beneficial direction)
    beneficial_direction: int     # -1 if lower is better, +1 if higher is better


def update(prior_mean: float, prior_sd: float, before: Sequence[float], after: Sequence[float],
           measurement_sd: float, lower_is_better: bool = True) -> ResponseEstimate:
    if len(before) != len(after) or not before:
        raise ValueError("need equal, non-empty before/after series")
    diffs = [a - b for a, b in zip(after, before)]
    n = len(diffs)
    obs_mean = statistics.fmean(diffs)
    obs_var = (measurement_sd ** 2) * 2 / n          # variance of mean paired difference
    prior_var = prior_sd ** 2
    post_var = 1 / (1 / prior_var + 1 / obs_var)
    post_mean = post_var * (prior_mean / prior_var + obs_mean / obs_var)
    direction = -1 if lower_is_better else 1
    z = (0 - post_mean) / math.sqrt(post_var)
    p_below_zero = 0.5 * (1 + math.erf(z / math.sqrt(2)))
    prob = p_below_zero if lower_is_better else 1 - p_below_zero
    return ResponseEstimate(post_mean, math.sqrt(post_var), n, prob, direction)


def to_personal_fit(est: ResponseEstimate) -> float:
    """Map probability of benefit to a 0-1 'personal fit' contribution (0.5 = uninformative)."""
    return round(0.2 + 0.8 * est.prob_benefit, 3)
