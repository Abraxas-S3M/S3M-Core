"""MX-47 — openFDA drug recall alerts surface as med_rec discrepancies."""

from __future__ import annotations

from src.medical.med_rec.discrepancies import detect_discrepancies


def test_recall_discrepancy_for_synthetic_drug() -> None:
    merged = [
        {
            "proposal_id": "prop-1",
            "display_name": "Synthetic Drug",
            "is_supplement": False,
            "dose_texts": [],
            "sources": [],
            "contributing_lines": [],
        }
    ]
    findings = detect_discrepancies(merged_proposals=merged, raw_source_lines=[])
    kinds = {f["kind"] for f in findings}
    assert "openfda_drug_recall" in kinds
