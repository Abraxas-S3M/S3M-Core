"""Fake evaluation harness hook for change-control tests (no external providers)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Dict


@dataclass(frozen=True)
class SyntheticEvaluationResult:
    evaluation_ref: str
    passed: bool
    scorecard: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evaluation_ref": self.evaluation_ref,
            "passed": self.passed,
            "scorecard": self.scorecard,
            "synthetic": True,
            "draft_notice": "DRAFT — clinician review required",
        }


def run_synthetic_change_evaluation(*, change_id: str, kind: str, target_ref: str) -> SyntheticEvaluationResult:
    """Deterministic pass/fail for engineering — refuses empty targets."""
    passed = bool(target_ref.strip()) and kind in {"model_version", "prompt_template", "monitoring_threshold"}
    ref = f"synthetic-eval-{change_id[:8]}-{uuid.uuid4().hex[:8]}"
    return SyntheticEvaluationResult(
        evaluation_ref=ref,
        passed=passed,
        scorecard={
            "cases": 3,
            "provider": "synthetic_harness",
            "metrics": {"schema_valid_rate": 1.0 if passed else 0.0},
        },
    )
