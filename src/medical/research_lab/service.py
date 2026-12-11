"""Molecular hypothesis lab orchestration — isolated jobs, manifest persistence, promotion gate."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, Optional

from src.medical.platform_hooks import append_audit, t
from src.medical.pet.principal import MedxPrincipal
from src.medical.research_lab.authz import assert_research_lab_principal
from src.medical.research_lab.constants import DRAFT_NOTICE, MODULE_VERSION
from src.medical.research_lab.contracts import (
    BoltzStructureJob,
    CellGemmaPerturbationJob,
    DEFAULT_RUNNER_CONTRACT,
    ScGptEmbeddingJob,
    submit_boltz_structure_job,
    submit_cellgemma_perturbation_job,
    submit_scgpt_embedding_job,
)
from src.medical.research_lab.manifest import build_run_manifest, validate_manifest_complete
from src.medical.research_lab.models import (
    ExperimentRunState,
    ExperimentSpec,
    MolecularModelKind,
    ResearchLabHealthResponse,
    ResearchLabOutputRecord,
    ValidatedStudyRecord,
)
from src.medical.research_lab.store import ResearchLabStore


class ResearchLabService:
    def __init__(self, *, store: Optional[ResearchLabStore] = None) -> None:
        self._store = store or ResearchLabStore()

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def health(self, *, principal: MedxPrincipal) -> ResearchLabHealthResponse:
        assert_research_lab_principal(principal)
        _ = t("health.banner", locale="en", domain="research_lab")
        append_audit("research_lab", "health_check", {"actor": principal.actor_id})
        return ResearchLabHealthResponse()

    def create_experiment(self, principal: MedxPrincipal, spec: ExperimentSpec) -> Dict[str, Any]:
        assert_research_lab_principal(principal)
        experiment_id = f"rlab-exp-{uuid.uuid4().hex[:12]}"
        self._store.save_experiment(experiment_id=experiment_id, spec=spec, created_at=self._now())
        append_audit(
            "research_lab",
            "experiment_created",
            {
                "experiment_id": experiment_id,
                "model_kind": spec.model_kind.value,
                "dataset_version": spec.dataset_version,
                "digest": spec.content_digest(),
            },
        )
        return {
            "experiment_id": experiment_id,
            "digest": spec.content_digest(),
            "draft_notice": DRAFT_NOTICE,
            "synthetic_non_identifying": True,
        }

    def run_experiment(
        self,
        principal: MedxPrincipal,
        *,
        experiment_id: str,
        admission_check: Optional[Any] = None,
    ) -> Dict[str, Any]:
        assert_research_lab_principal(principal)
        spec = self._store.get_experiment(experiment_id)
        if spec is None:
            raise KeyError(f"unknown experiment {experiment_id}")
        run_id = f"rlab-run-{uuid.uuid4().hex[:12]}"
        job_result = self._dispatch_job(spec, admission_check=admission_check)
        manifest = build_run_manifest(
            experiment_id=experiment_id,
            run_id=run_id,
            spec=spec,
            runner_contract=DEFAULT_RUNNER_CONTRACT.to_dict(),
            job_result=job_result.to_dict(),
        )
        completeness = validate_manifest_complete(manifest)
        if completeness:
            self._store.save_run(
                run_id=run_id,
                experiment_id=experiment_id,
                state=ExperimentRunState.FAILED,
                manifest=manifest,
                output=None,
                created_at=self._now(),
            )
            raise RuntimeError(f"manifest incomplete: {', '.join(completeness)}")

        output_id = f"rlab-out-{uuid.uuid4().hex[:12]}"
        output = ResearchLabOutputRecord(
            output_id=output_id,
            experiment_id=experiment_id,
            run_id=run_id,
            manifest=manifest,
        )
        self._store.save_run(
            run_id=run_id,
            experiment_id=experiment_id,
            state=ExperimentRunState.COMPLETED,
            manifest=manifest,
            output=output,
            created_at=self._now(),
        )
        append_audit(
            "research_lab",
            "experiment_run_completed",
            {"experiment_id": experiment_id, "run_id": run_id, "output_id": output_id},
        )
        return {
            "run_id": run_id,
            "output": output.to_public_dict(),
            "manifest": manifest.to_dict(),
            "draft_notice": DRAFT_NOTICE,
        }

    def _dispatch_job(self, spec: ExperimentSpec, *, admission_check: Optional[Any] = None):
        params = spec.parameters
        if spec.model_kind == MolecularModelKind.CELLGEMMA:
            job = CellGemmaPerturbationJob(
                dataset_version=spec.dataset_version,
                perturbation_target=str(params.get("perturbation_target") or "GENE-0001"),
                top_k=int(params.get("top_k") or 50),
                synthetic_cohort_ref=spec.synthetic_cohort_ref,
            )
            return submit_cellgemma_perturbation_job(job, admission_check=admission_check)
        if spec.model_kind == MolecularModelKind.SCGPT:
            job = ScGptEmbeddingJob(
                dataset_version=spec.dataset_version,
                gene_set_id=str(params.get("gene_set_id") or "gs-synthetic-001"),
                synthetic_cohort_ref=spec.synthetic_cohort_ref,
            )
            return submit_scgpt_embedding_job(job, admission_check=admission_check)
        job = BoltzStructureJob(
            dataset_version=spec.dataset_version,
            target_uniprot_id=str(params.get("target_uniprot_id") or "P04637"),
            synthetic_complex_ref=str(params.get("synthetic_complex_ref") or "synthetic-structure-fixture-v1"),
        )
        return submit_boltz_structure_job(job, admission_check=admission_check)

    def promote_output(
        self,
        principal: MedxPrincipal,
        *,
        output_id: str,
        summary: str,
    ) -> Dict[str, Any]:
        """Record human-validated study — still not auto-wired into care cards."""
        assert_research_lab_principal(principal)
        if principal.role not in {"auditor", "researcher", "medx_demo"}:
            raise PermissionError("promotion requires researcher or auditor role")
        record = ValidatedStudyRecord(
            study_record_id=f"rlab-study-{uuid.uuid4().hex[:10]}",
            source_output_id=output_id,
            validated_by=principal.actor_id,
            validated_at=self._now(),
            summary=summary,
        )
        self._store.save_validated_study(record, created_at=self._now())
        append_audit(
            "research_lab",
            "validated_study_recorded",
            {"study_record_id": record.study_record_id, "source_output_id": output_id},
        )
        return {
            "study_record": record.model_dump(mode="json"),
            "still_requires_care_integration": True,
            "draft_notice": DRAFT_NOTICE,
        }

    def status(self) -> Dict[str, Any]:
        return {
            "module_version": MODULE_VERSION,
            "isolated_from_care": True,
            "draft_notice": DRAFT_NOTICE,
        }


@lru_cache(maxsize=1)
def get_research_lab_service() -> ResearchLabService:
    return ResearchLabService()


def reset_research_lab_service_cache() -> None:
    get_research_lab_service.cache_clear()
