"""Offline grounding eval harness thresholds (MX-51)."""

from __future__ import annotations

import json
from pathlib import Path

from src.medical.grounding.eval_harness import FakeKnowledgeSearch, load_cases, load_thresholds, run_eval

_REPO = Path(__file__).resolve().parents[3]


def test_grounding_eval_harness_passes() -> None:
    hits = json.loads((_REPO / "evals/medx_grounding/knowledge_hits.json").read_text(encoding="utf-8"))
    report = run_eval(
        cases=load_cases(_REPO / "evals/medx_grounding/questions.json"),
        knowledge=FakeKnowledgeSearch(hits),
        thresholds=load_thresholds(_REPO / "configs/medical/medx_grounding_eval.yaml"),
    )
    assert report["harness_passed"]
