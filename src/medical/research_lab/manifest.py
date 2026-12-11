"""Build and validate reproducibility manifests for molecular hypothesis runs."""

from __future__ import annotations

import sys
from typing import Any, Dict

from src.medical.research_lab.constants import MODULE_VERSION
from src.medical.research_lab.models import ExperimentSpec, ReproducibilityManifest


def current_software_environment() -> Dict[str, str]:
    return {
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "module_version": MODULE_VERSION,
        "repository_sha": "synthetic-demo-sha",
    }


def build_run_manifest(
    *,
    experiment_id: str,
    run_id: str,
    spec: ExperimentSpec,
    runner_contract: Dict[str, Any],
    job_result: Dict[str, Any],
) -> ReproducibilityManifest:
    return ReproducibilityManifest(
        experiment_id=experiment_id,
        run_id=run_id,
        experiment_digest=spec.content_digest(),
        model_kind=spec.model_kind,
        dataset_version=spec.dataset_version,
        parameters=dict(spec.parameters),
        runner_contract=dict(runner_contract),
        software_environment=current_software_environment(),
        job_result=dict(job_result),
    )


def validate_manifest_complete(manifest: ReproducibilityManifest) -> list[str]:
    return manifest.completeness_errors()
