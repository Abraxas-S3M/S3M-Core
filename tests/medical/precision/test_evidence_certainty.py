import pytest

from src.medical.precision.evidence_certainty import Certainty, EvidenceBody, grade


def test_large_rct_body_is_high():
    r = grade(EvidenceBody("meta_analysis_rct", total_participants=5000, n_studies=8, i_squared=20))
    assert r.certainty == Certainty.HIGH


def test_small_heterogeneous_rcts_downgrade_twice():
    r = grade(EvidenceBody("meta_analysis_rct", total_participants=300, n_studies=6, i_squared=80))
    assert r.certainty == Certainty.LOW
    assert any("inconsistency" in x for x in r.reasons) and any("imprecision" in x for x in r.reasons)


def test_traditional_use_never_raises_certainty():
    r = grade(EvidenceBody("case_series", traditional_use_documented=True))
    assert r.certainty == Certainty.VERY_LOW and r.traditional_use


def test_observational_upgrade_requires_no_downgrade():
    up = grade(EvidenceBody("cohort", total_participants=20000, large_effect=True))
    assert up.certainty == Certainty.MODERATE
    no_up = grade(EvidenceBody("cohort", total_participants=200, large_effect=True))
    assert no_up.certainty == Certainty.VERY_LOW


def test_unknown_design_rejected():
    with pytest.raises(ValueError):
        grade(EvidenceBody("anecdote"))
