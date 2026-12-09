"""Reproduce reviewed study runs from saved manifests — version resolution fails closed."""

from __future__ import annotations

import sys
from typing import Any, Dict, List, Optional, Tuple

from src.medical.research.models import (
    StudyPurpose,
    StudyRunManifest,
    ValidationFailureCode,
)
from src.medical.research.repository import ResearchRepository
from src.medical.research.constants import ANALYSIS_CODE_COMPLETENESS, ANALYSIS_CODE_FORECAST_PERF
from src.medical.research.workflows import execute_workflow, validate_output_shape


def canonical_analysis_code(purpose: StudyPurpose) -> str:
    if purpose == StudyPurpose.COHORT_COMPLETENESS:
        return ANALYSIS_CODE_COMPLETENESS
    return ANALYSIS_CODE_FORECAST_PERF


def repository_sha() -> str:
    return "synthetic-demo-sha"


def current_software_environment() -> Dict[str, str]:
    return {
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "workspace_module_version": "medx.research_workspace.v1",
        "repository_sha": repository_sha(),
    }


def resolve_manifest_inputs(
    repo: ResearchRepository,
    manifest: StudyRunManifest,
    *,
    tenant_id: str,
) -> Tuple[Optional[List[Any]], List[Dict[str, Any]]]:
    errors: List[Dict[str, Any]] = []
    cells = []
    for ref in manifest.input_aggregates:
        cell = repo.get_aggregate(
            tenant_id=tenant_id,
            aggregate_id=ref.aggregate_id,
            version=ref.version,
            site_id=ref.site_id,
        )
        if cell is None:
            errors.append(
                {
                    "code": ValidationFailureCode.INPUT_VERSION_UNAVAILABLE.value,
                    "detail": f"aggregate {ref.aggregate_id}@{ref.version} site {ref.site_id} not found",
                }
            )
            continue
        if cell.digest != ref.digest:
            errors.append(
                {
                    "code": ValidationFailureCode.DIGEST_MISMATCH.value,
                    "detail": f"digest mismatch for {ref.site_id}",
                    "expected": ref.digest,
                    "actual": cell.digest,
                }
            )
    if errors:
        return None, errors
    for ref in manifest.input_aggregates:
        cell = repo.get_aggregate(
            tenant_id=tenant_id,
            aggregate_id=ref.aggregate_id,
            version=ref.version,
            site_id=ref.site_id,
        )
        if cell:
            cells.append(cell)
    return cells, []


def validate_manifest_against_workspace(
    repo: ResearchRepository,
    manifest: StudyRunManifest,
    *,
    tenant_id: str,
    expected_analysis_code: Optional[str] = None,
    expected_policy: Optional[str] = None,
) -> List[Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    grant = repo.get_grant(manifest.study_approval_id)
    if grant is None:
        errors.append(
            {"code": ValidationFailureCode.EXPIRED_STUDY_APPROVAL.value, "detail": "approval missing"}
        )
    elif grant.is_expired():
        errors.append(
            {"code": ValidationFailureCode.EXPIRED_STUDY_APPROVAL.value, "detail": "approval expired"}
        )
    elif grant.policy_version != manifest.policy_version:
        errors.append(
            {
                "code": ValidationFailureCode.POLICY_MISMATCH.value,
                "detail": "manifest policy differs from active approval",
            }
        )

    cohort = repo.get_cohort(manifest.cohort_approval_id, manifest.approved_cohort_version)
    if cohort is None:
        errors.append(
            {
                "code": ValidationFailureCode.INPUT_VERSION_UNAVAILABLE.value,
                "detail": "cohort approval version not found",
            }
        )

    if expected_analysis_code and manifest.analysis_code_version != expected_analysis_code:
        errors.append(
            {
                "code": ValidationFailureCode.CODE_VERSION_MISMATCH.value,
                "detail": "analysis code version mismatch",
            }
        )
    if expected_policy and manifest.policy_version != expected_policy:
        errors.append(
            {"code": ValidationFailureCode.POLICY_MISMATCH.value, "detail": "expected policy mismatch"}
        )

    if manifest.analysis_code_version != canonical_analysis_code(manifest.study_purpose):
        errors.append(
            {"code": ValidationFailureCode.CODE_VERSION_MISMATCH.value, "detail": "manifest code pin"}
        )

    _, input_errors = resolve_manifest_inputs(repo, manifest, tenant_id=tenant_id)
    errors.extend(input_errors)
    return errors


def reproduce_from_manifest(
    repo: ResearchRepository,
    manifest: StudyRunManifest,
    *,
    tenant_id: str,
) -> Dict[str, Any]:
    """Re-execute analysis using resolved aggregate versions recorded in the manifest."""
    errors = validate_manifest_against_workspace(repo, manifest, tenant_id=tenant_id)
    cells, input_errors = resolve_manifest_inputs(repo, manifest, tenant_id=tenant_id)
    errors.extend(input_errors)
    if errors:
        return {"reproduced": False, "validation_errors": errors}
    assert cells is not None
    output, metrics = execute_workflow(
        manifest.study_purpose,
        cells,
        parameters=manifest.parameters,
        policy_version=manifest.policy_version,
    )
    shape_ok = validate_output_shape(manifest.study_purpose, output)
    if not shape_ok:
        errors.append({"code": ValidationFailureCode.SHAPE_VALIDATION_FAILED.value})
    return {
        "reproduced": shape_ok and not errors,
        "numerical_output": output,
        "metrics": [m.to_dict() for m in metrics],
        "validation_errors": errors,
        "manifest_run_id": manifest.run_id,
    }