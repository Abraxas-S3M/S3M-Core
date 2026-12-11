"""Clinician insight tests."""

from __future__ import annotations

from src.medical.insights import build_clinician_insights
from src.medical.patient360 import build_patient_360


def test_insights_require_human_review() -> None:
    dash = build_patient_360(seed=42)
    insights = build_clinician_insights(dash)
    assert insights["human_review_required"] is True
    assert insights["review_status"] == "pending_clinician"
    assert insights["model_provenance"]["execution_performed"] is False
    assert insights["safety"]["allowed"] is True
