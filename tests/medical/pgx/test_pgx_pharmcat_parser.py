"""PharmCAT recorded fixture → phenotype rows."""

from __future__ import annotations

import json
from pathlib import Path

from src.medical.pgx.pharmcat_adapter import load_recorded_pharmcat_report, parse_pharmcat_report

_REPO = Path(__file__).resolve().parents[3]
_RECORDED = _REPO / "fixtures" / "medical" / "pgx" / "pharmcat_recorded_output.json"


def test_parse_recorded_pharmcat_output_matches_expected_genes() -> None:
    phenotypes = load_recorded_pharmcat_report(_RECORDED)
    by_gene = {p.gene: p for p in phenotypes}
    assert by_gene["CYP2C19"].phenotype == "intermediate_metabolizer"
    assert by_gene["CYP2C19"].pharmcat_version.startswith("2.15.4")
    assert by_gene["SLCO1B1"].phenotype == "decreased_function"


def test_parse_pharmcat_report_rejects_bad_shape() -> None:
    doc = json.loads(_RECORDED.read_text(encoding="utf-8"))
    doc["geneResults"] = "not-a-list"
    try:
        parse_pharmcat_report(doc)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
