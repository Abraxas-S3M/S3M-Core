"""Versioned export of authorized aggregate research results and provenance."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.research.authz import ResearchAuthorizationError
from src.medical.research.constants import EXPORT_SCHEMA_VERSION, SYNTHETIC_LABEL
from src.medical.research.models import StudyRunRecord, ValidationFailureCode


def build_authorized_export(
    run: StudyRunRecord,
    *,
    export_allowed: bool,
) -> Dict[str, Any]:
    if not export_allowed:
        raise ResearchAuthorizationError(
            ValidationFailureCode.EXPORT_DENIED.value,
        )
    metrics_out: List[Dict[str, Any]] = []
    for metric in run.metrics:
        row = metric.to_dict()
        if metric.policy_suppressed:
            row["headline_value"] = None
        metrics_out.append(row)
    return {
        "export_schema_version": EXPORT_SCHEMA_VERSION,
        "synthetic_label": SYNTHETIC_LABEL,
        "run_id": run.run_id,
        "state": run.state.value,
        "study_purpose": run.manifest.study_purpose.value,
        "manifest": run.manifest.to_dict(),
        "metrics": metrics_out,
        "numerical_output": run.numerical_output,
        "provenance": {
            "initiated_by": run.manifest.initiated_by,
            "reviewed_by": run.manifest.reviewed_by,
            "input_aggregates": [a.to_dict() for a in run.manifest.input_aggregates],
            "analysis_code_version": run.manifest.analysis_code_version,
            "policy_version": run.manifest.policy_version,
        },
        "non_identifying": True,
    }