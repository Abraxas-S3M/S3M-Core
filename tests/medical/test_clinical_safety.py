"""Clinical safety guard tests."""

from __future__ import annotations

from src.medical.clinical_safety import evaluate_clinical_output, scan_for_treatment_orders


def test_blocks_treatment_order_language() -> None:
    text = "Recommend we prescribe patient on higher dose immediately."
    verdict = evaluate_clinical_output(text)
    assert verdict.allowed is False
    assert verdict.human_review_required is True
    assert scan_for_treatment_orders(text)


def test_allows_neutral_summary() -> None:
    text = "Synthetic HbA1c elevated; clinician review suggested."
    verdict = evaluate_clinical_output(text)
    assert verdict.allowed is True
