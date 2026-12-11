import math

from src.medical.precision.diagnostic_confidence import Candidate, differential, next_best_test, posterior


def _cands():
    return [
        Candidate("pneumonia", 0.30, {"fever": (2.0, 0.5), "crackles": (2.6, 0.6), "cxr_infiltrate": (8.0, 0.1)}),
        Candidate("heart_failure", 0.20, {"crackles": (2.0, 0.7), "bnp_high": (5.0, 0.1), "fever": (0.6, 1.2)}),
        Candidate("copd_exacerbation", 0.25, {"wheeze": (3.0, 0.6), "fever": (1.0, 1.0)}),
    ]


def test_positive_high_lr_finding_raises_probability():
    c = _cands()[0]
    before, _ = posterior(c, {})
    after, notes = posterior(c, {"cxr_infiltrate": True})
    assert after > before and "LR 8" in notes[0]


def test_differential_sums_to_one_with_explicit_remainder():
    d = differential(_cands(), {"fever": True, "crackles": True})
    assert math.isclose(sum(r.probability for r in d), 1.0, rel_tol=1e-9)
    assert d[-1].dx_id == "other_or_not_listed" and d[-1].probability >= 0.1 - 1e-9


def test_next_best_test_prefers_discriminating_test():
    gains = next_best_test(_cands(), {"fever": True, "crackles": True}, ["cxr_infiltrate", "bnp_high", "wheeze"])
    assert gains[0][0] in {"cxr_infiltrate", "bnp_high"} and gains[0][1] > 0
    assert all(g >= -1e-9 for _, g in gains)
