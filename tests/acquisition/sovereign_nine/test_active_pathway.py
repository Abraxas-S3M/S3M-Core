"""Pathway readiness is fail-closed until integrity, security, and license gates pass."""

from __future__ import annotations

from src.acquisition.sovereign_nine.active.pathway import (
    AcquisitionPathwayStage,
    evaluate_pathway_readiness,
)
from src.acquisition.sovereign_nine.active.registry import load_active_registry


def test_gpt_oss_not_ready_for_runtime_staged_by_default() -> None:
    reg = load_active_registry()
    record = reg.model_by_id("gpt_oss_120b")
    assert record is not None
    report = evaluate_pathway_readiness(record, target=AcquisitionPathwayStage.RUNTIME_STAGED)
    assert report.ready is False
    assert report.blockers