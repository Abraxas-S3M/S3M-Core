from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.medical.disease_knowledge.lr_draft import assemble_table, lr_from_sens_spec


def test_lr_maths_from_sens_spec() -> None:
    lr_pos, lr_neg = lr_from_sens_spec(0.8, 0.9)
    assert lr_pos == pytest.approx(0.8 / 0.1)
    assert lr_neg == pytest.approx(0.2 / 0.9)


def test_assemble_table_requires_citations_per_row() -> None:
    with pytest.raises(ValueError, match="citation"):
        assemble_table(
            table_id="t1",
            presentation="fever cough",
            rows=[{"dx_id": "dx", "finding": "fever", "sensitivity": 0.5, "specificity": 0.5, "citations": []}],
        )


def test_draft_script_fixture(tmp_path: Path) -> None:
    from scripts.medical.dx_lr_draft import main
    import sys

    out = tmp_path / "draft.yaml"
    fixture = Path("fixtures/medical/disease_knowledge/lr_draft_rows.json")
    argv = [
        "dx_lr_draft",
        "--presentation",
        "synthetic fever",
        "--table-id",
        "draft_fixture",
        "--out",
        str(out),
        "--fixture-json",
        str(fixture),
    ]
    old = sys.argv
    sys.argv = argv
    try:
        assert main() == 0
    finally:
        sys.argv = old
    text = out.read_text(encoding="utf-8")
    assert "status: draft" in text
    assert "approved_by: ''" in text or 'approved_by: ""' in text
