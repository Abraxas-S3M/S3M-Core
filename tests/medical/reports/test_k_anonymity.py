"""Commander aggregate disclosure — small-cell suppression."""

from __future__ import annotations

from src.medical.reports.k_anonymity import DEFAULT_K, apply_k_anonymity


def test_suppresses_cells_below_k() -> None:
    rows = [
        {"unit": "A", "condition": "htn", "count": 42},
        {"unit": "B", "condition": "htn", "count": 8},
    ]
    published, suppressed = apply_k_anonymity(rows, k=DEFAULT_K)
    assert "B|htn" in suppressed
    bravo = next(r for r in published if r["unit"] == "B")
    assert bravo["count"] is None
    assert bravo["suppressed"] is True
    alpha = next(r for r in published if r["unit"] == "A")
    assert alpha["count"] == 42
    assert alpha["suppressed"] is False
