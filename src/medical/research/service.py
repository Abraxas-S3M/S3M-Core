"""MEDX research workspace orchestration — manifests, lifecycle, and reproducibility."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from src.medical.pet.principal import MedxPrincipal
from src.medical.research.authz import ResearchAuthorizationError, assert_research_role
from src.medical.research.constants import (
    ANALYSIS_CODE_COMPLETENESS,
    ANALYSIS_CODE_FORECAST_PERF,
    DEFAULT_RESEARCH_POLICY,
    MANIFEST_SCHEMA_VERSION,
    METRIC_DEFS_COMPLETENESS,
    METRIC_DEFS_FORECAST_PERF,
    SYNTHETIC_LABEL,
    WORKSPACE_MODULE_VERSION,
)
from src.medical.research.export import build_authorized_export
from src.medical.research.federated import FederatedAggregateCell
from src.medical.research.models import (
    AggregateInputRef,
    DataCheckpointRef,
    SiteParticipation,
    SoftwareEnvironment,
    StudyPurpose,
    StudyRunManifest,
    StudyRunRecord,
    StudyRunState,
    ValidationFailureCode,
)
from src.medical.research.reproducibility import (
    current_software_environment,
    reproduce_from_manifest,
    validate_manifest_against_workspace,
)
from src.medical.research.repository import ResearchRepository
from src.medical.research.workflows import execute_workflow, validate_output_shape


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_run_id() -> str:
    return f"run-{uuid.uuid4().hex[:12]}"


def _resume_token(run_id: str, step: str) -> str:
    return hashlib.sha256(f"{run_id}:{step}".encode()).hexdigest()[:24]


class MedxResearchWorkspaceService:
    def __init__(self, repo: Optional[ResearchRepository] = None) -> None:
        self._repo = repo or ResearchRepository()

    @property
    def repository(self) -> ResearchRepository:
        return self._repo

    def _analysis_bundle(self, purpose: StudyPurpose) -> tuple[str, str]:
        if purpose == StudyPurpose.COHORT_COMPLETENESS:
            return ANALYSIS_CODE_COMPLETENESS, METRIC_DEFS_COMPLETENESS
        return ANALYSIS_CODE_FORECAST_PERF, METRIC_DEFS_FORECAST_PERF

    def _default_input_refs(
        self, *, tenant_id: str, aggregate_id: str, site_versions: Dict[str, str]
    ) -> List[AggregateInputRef]:
        refs: List[AggregateInputRef] = []
        for site_id, version in site_versions.items():
            cell = self._repo.get_aggregate(
                tenant_id=tenant_id,
                aggregate_id=aggregate_id,
                version=version,
                site_id=site_id,
            )
            if cell is None:
                continue
            refs.append(
                AggregateInputRef(
                    aggregate_id=cell.aggregate_id,
                    version=cell.version,
                    digest=cell.digest,
                    site_id=cell.site_id,
                )
            )
        return refs

    def begin_run(
        self,
        principal: MedxPrincipal,
        *,
        study_approval_id: str,
        site_versions: Optional[Dict[str, str]] = None,
        parameters: Optional[Dict[str, Any]] = None,
        prior_run_id: Optional[str] = None,
        input_change_summary: Optional[List[Dict[str, Any]]] = None,
        analysis_code_version: Optional[str] = None,
        policy_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        assert_research_role(principal.role)
        grant = self._repo.get_grant(study_approval_id)
        if grant is None or grant.tenant_id != principal.tenant_id:
            raise ResearchAuthorizationError("unknown study approval")
        if grant.study_purpose != StudyPurpose.COHORT_COMPLETENESS and grant.study_purpose != StudyPurpose.FORECAST_PERFORMANCE:
            raise ResearchAuthorizationError("unsupported purpose")
        if grant.is_expired():
            raise ResearchAuthorizationError(ValidationFailureCode.EXPIRED_STUDY_APPROVAL.value)

        purpose = grant.study_purpose
        code_default, metric_defs = self._analysis_bundle(purpose)
        code_ver = analysis_code_version or code_default
        pol_ver = policy_version or grant.policy_version

        versions = site_versions or {
            "site-alpha": "v1",
            "site-beta": "v1",
            "site-gamma": "v1",
        }
        aggregate_id = "agg-synth-forecast-demo"
        input_refs = self._default_input_refs(
            tenant_id=principal.tenant_id, aggregate_id=aggregate_id, site_versions=versions
        )
        for site_id, version in versions.items():
            if not any(r.site_id == site_id and r.version == version for r in input_refs):
                raise ResearchAuthorizationError(
                    f"{ValidationFailureCode.INPUT_VERSION_UNAVAILABLE.value}: {site_id}@{version}"
                )

        participation: List[SiteParticipation] = []
        checkpoints: List[DataCheckpointRef] = []
        for ref in input_refs:
            cell = self._repo.get_aggregate(
                tenant_id=principal.tenant_id,
                aggregate_id=ref.aggregate_id,
                version=ref.version,
                site_id=ref.site_id,
            )
            if cell:
                participation.append(
                    SiteParticipation(
                        site_id=cell.site_id,
                        participated=True,
                        checkpoint_id=cell.checkpoint_id,
                    )
                )
                checkpoints.append(
                    DataCheckpointRef(
                        checkpoint_id=cell.checkpoint_id,
                        recorded_at=_utc_now(),
                        label=f"{cell.site_id} aggregate checkpoint",
                    )
                )

        run_id = _new_run_id()
        sw = current_software_environment()
        manifest = StudyRunManifest(
            manifest_schema_version=MANIFEST_SCHEMA_VERSION,
            run_id=run_id,
            study_purpose=purpose,
            study_approval_id=study_approval_id,
            approved_cohort_version=grant.approved_cohort_version,
            cohort_approval_id=grant.cohort_approval_id,
            input_aggregates=input_refs,
            site_participation=participation,
            data_checkpoints=checkpoints,
            analysis_code_version=code_ver,
            metric_definitions_version=metric_defs,
            policy_version=pol_ver,
            parameters=dict(parameters or {"min_sites": 2}),
            software_environment=SoftwareEnvironment(**sw),
            initiated_by=principal.actor_id,
            reviewed_by=None,
            prior_run_id=prior_run_id,
            input_change_summary=input_change_summary,
            resume_token=_resume_token(run_id, "draft"),
        )
        record = StudyRunRecord(
            run_id=run_id,
            tenant_id=principal.tenant_id,
            state=StudyRunState.DRAFT,
            manifest=manifest,
            created_at=_utc_now(),
            updated_at=_utc_now(),
            interrupted=False,
        )
        self._repo.save_run(record)
        return {"run": record.to_dict(), "synthetic_label": SYNTHETIC_LABEL}

    def execute_run(
        self,
        principal: MedxPrincipal,
        *,
        run_id: str,
        simulate_interrupt_before_finalize: bool = False,
        resume_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        assert_research_role(principal.role)
        record = self._repo.get_run(run_id)
        if record is None or record.tenant_id != principal.tenant_id:
            raise KeyError(run_id)

        if record.interrupted:
            if not resume_token or resume_token != record.manifest.resume_token:
                return {
                    "run_id": run_id,
                    "resumable": True,
                    "expected_resume_token": record.manifest.resume_token,
                    "state": record.state.value,
                }
            grant = self._repo.get_grant(record.manifest.study_approval_id)
            if grant is not None:
                from src.medical.access_lifecycle.bridge import workflow_principal_from_pet
                from src.medical.access_lifecycle.enforcement import assert_worker_resume
                from src.medical.access_lifecycle.fixtures import FIXTURE_GRANT_IDS
                from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

                wprincipal = workflow_principal_from_pet(
                    principal,
                    access_grant_ids=frozenset({FIXTURE_GRANT_IDS["research_purpose"]}),
                )
                lifecycle = get_medx_access_lifecycle_service()
                if lifecycle.lifecycle_enabled_for(wprincipal):
                    assert_worker_resume(
                        lifecycle,
                        principal=wprincipal,
                        job_id=run_id,
                        grant_id=FIXTURE_GRANT_IDS["research_purpose"],
                        bound_revision=1,
                        purpose=grant.study_purpose.value,
                    )

        canonical_code, _ = self._analysis_bundle(record.manifest.study_purpose)
        errors = validate_manifest_against_workspace(
            self._repo,
            record.manifest,
            tenant_id=principal.tenant_id,
            expected_analysis_code=canonical_code,
        )
        if record.manifest.analysis_code_version != canonical_code:
            errors.append(
                {
                    "code": ValidationFailureCode.CODE_VERSION_MISMATCH.value,
                    "detail": record.manifest.analysis_code_version,
                }
            )
        cells: List[FederatedAggregateCell] = []
        for ref in record.manifest.input_aggregates:
            cell = self._repo.get_aggregate(
                tenant_id=principal.tenant_id,
                aggregate_id=ref.aggregate_id,
                version=ref.version,
                site_id=ref.site_id,
            )
            if cell is None:
                errors.append(
                    {
                        "code": ValidationFailureCode.INPUT_VERSION_UNAVAILABLE.value,
                        "detail": ref.site_id,
                    }
                )
            elif cell.digest != ref.digest:
                errors.append(
                    {"code": ValidationFailureCode.DIGEST_MISMATCH.value, "detail": ref.site_id}
                )
            else:
                cells.append(cell)

        if errors:
            record.state = StudyRunState.VALIDATION_FAILED
            record.validation_errors = errors
            record.updated_at = _utc_now()
            self._repo.save_run(record)
            return {"run": record.to_dict(), "executed": False}

        if simulate_interrupt_before_finalize:
            record.interrupted = True
            record.manifest.resume_token = _resume_token(run_id, "mid_compute")
            record.updated_at = _utc_now()
            self._repo.save_run(record)
            return {
                "run_id": run_id,
                "interrupted": True,
                "resume_token": record.manifest.resume_token,
                "state": record.state.value,
            }

        output, metrics = execute_workflow(
            record.manifest.study_purpose,
            cells,
            parameters=record.manifest.parameters,
            policy_version=record.manifest.policy_version,
        )
        shape_ok = validate_output_shape(record.manifest.study_purpose, output)
        if not shape_ok:
            record.state = StudyRunState.VALIDATION_FAILED
            record.validation_errors = [
                {"code": ValidationFailureCode.SHAPE_VALIDATION_FAILED.value}
            ]
        else:
            record.numerical_output = output
            record.metrics = metrics
            record.shape_valid = True
            record.interrupted = False
            record.manifest.resume_token = _resume_token(run_id, "ready_review")
        record.updated_at = _utc_now()
        self._repo.save_run(record)
        return {"run": record.to_dict(), "executed": shape_ok}

    def review_run(
        self,
        principal: MedxPrincipal,
        *,
        run_id: str,
    ) -> Dict[str, Any]:
        assert_research_role(principal.role)
        record = self._repo.get_run(run_id)
        if record is None or record.tenant_id != principal.tenant_id:
            raise KeyError(run_id)
        if not record.shape_valid or record.state == StudyRunState.VALIDATION_FAILED:
            raise ValueError("cannot review run that failed validation")
        record.manifest.reviewed_by = principal.actor_id
        record.state = StudyRunState.REVIEWED
        record.updated_at = _utc_now()
        self._repo.save_run(record)
        return {"run": record.to_dict()}

    def supersede_after_site_correction(
        self,
        principal: MedxPrincipal,
        *,
        prior_run_id: str,
        corrected_site_id: str = "site-alpha",
        corrected_version: str = "v1-corrected-alpha",
    ) -> Dict[str, Any]:
        prior = self._repo.get_run(prior_run_id)
        if prior is None or prior.state != StudyRunState.REVIEWED:
            raise ValueError("prior run must be reviewed")
        prior.state = StudyRunState.SUPERSEDED
        prior.updated_at = _utc_now()
        self._repo.save_run(prior)

        old_ref = next(
            (r for r in prior.manifest.input_aggregates if r.site_id == corrected_site_id),
            None,
        )
        changes: List[Dict[str, Any]] = []
        if old_ref:
            changes.append(
                {
                    "site_id": corrected_site_id,
                    "field": "aggregate_version",
                    "from_version": old_ref.version,
                    "to_version": corrected_version,
                }
            )

        site_versions = {r.site_id: r.version for r in prior.manifest.input_aggregates}
        site_versions[corrected_site_id] = corrected_version

        begun = self.begin_run(
            principal,
            study_approval_id=prior.manifest.study_approval_id,
            site_versions=site_versions,
            parameters=prior.manifest.parameters,
            prior_run_id=prior_run_id,
            input_change_summary=changes,
            analysis_code_version=prior.manifest.analysis_code_version,
            policy_version=prior.manifest.policy_version,
        )
        new_id = begun["run"]["run_id"]
        self.execute_run(principal, run_id=new_id)
        self.review_run(principal, run_id=new_id)
        new_rec = self._repo.get_run(new_id)
        return {
            "prior_run_id": prior_run_id,
            "prior_state": StudyRunState.SUPERSEDED.value,
            "new_run": new_rec.to_dict() if new_rec else None,
            "input_change_summary": changes,
        }

    def withdraw_run(self, principal: MedxPrincipal, *, run_id: str) -> Dict[str, Any]:
        assert_research_role(principal.role)
        record = self._repo.get_run(run_id)
        if record is None:
            raise KeyError(run_id)
        record.state = StudyRunState.WITHDRAWN
        record.updated_at = _utc_now()
        self._repo.save_run(record)
        return {"run": record.to_dict()}

    def compare_runs(
        self,
        principal: MedxPrincipal,
        *,
        left_run_id: str,
        right_run_id: str,
    ) -> Dict[str, Any]:
        left = self._repo.get_run(left_run_id)
        right = self._repo.get_run(right_run_id)
        if left is None or right is None:
            raise KeyError("run not found")
        if left.tenant_id != principal.tenant_id:
            raise ResearchAuthorizationError("tenant mismatch")

        def metric_map(rec: StudyRunRecord) -> Dict[str, Any]:
            return {m.metric_id: m.to_dict() for m in rec.metrics}

        lm, rm = metric_map(left), metric_map(right)
        deltas = []
        for mid in sorted(set(lm) | set(rm)):
            a, b = lm.get(mid), rm.get(mid)
            deltas.append(
                {
                    "metric_id": mid,
                    "left_headline": None if not a else a.get("headline_value"),
                    "right_headline": None if not b else b.get("headline_value"),
                    "left_completion": None if not a else a.get("completion_state"),
                    "right_completion": None if not b else b.get("completion_state"),
                    "left_denominator": None if not a else a.get("denominator"),
                    "right_denominator": None if not b else b.get("denominator"),
                    "completeness_before_headline": "incomplete" in mid or "follow_up" in mid,
                }
            )

        return {
            "synthetic_label": SYNTHETIC_LABEL,
            "left_run_id": left_run_id,
            "right_run_id": right_run_id,
            "input_change_summary": right.manifest.input_change_summary,
            "metric_deltas": deltas,
            "left": left.to_dict(),
            "right": right.to_dict(),
        }

    def reproduce_run(self, principal: MedxPrincipal, *, run_id: str) -> Dict[str, Any]:
        assert_research_role(principal.role)
        record = self._repo.get_run(run_id)
        if record is None:
            raise KeyError(run_id)
        return reproduce_from_manifest(self._repo, record.manifest, tenant_id=principal.tenant_id)

    def export_run(self, principal: MedxPrincipal, *, run_id: str) -> Dict[str, Any]:
        assert_research_role(principal.role)
        record = self._repo.get_run(run_id)
        if record is None:
            raise KeyError(run_id)
        grant = self._repo.get_grant(record.manifest.study_approval_id)
        allowed = bool(grant and grant.export_allowed)
        if grant is not None:
            from src.medical.access_lifecycle.bridge import workflow_principal_from_pet
            from src.medical.access_lifecycle.enforcement import assert_export_release
            from src.medical.access_lifecycle.fixtures import FIXTURE_GRANT_IDS
            from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

            wprincipal = workflow_principal_from_pet(
                principal,
                access_grant_ids=frozenset({FIXTURE_GRANT_IDS["research_purpose"]}),
            )
            lifecycle = get_medx_access_lifecycle_service()
            if lifecycle.lifecycle_enabled_for(wprincipal):
                assert_export_release(
                    lifecycle,
                    principal=wprincipal,
                    export_run_id=run_id,
                    purpose=grant.study_purpose.value,
                )
        return build_authorized_export(record, export_allowed=allowed)

    def status(self) -> Dict[str, Any]:
        return {
            "module": WORKSPACE_MODULE_VERSION,
            "synthetic_label": SYNTHETIC_LABEL,
            "supported_workflows": [p.value for p in StudyPurpose],
            "default_policy": DEFAULT_RESEARCH_POLICY,
        }


@lru_cache(maxsize=1)
def get_medx_research_service() -> MedxResearchWorkspaceService:
    return MedxResearchWorkspaceService()


def reset_medx_research_service_cache() -> None:
    get_medx_research_service.cache_clear()