"""CellGemma, scGPT, and Boltz job contracts — isolated runner, synthetic inputs only."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from src.medical.admission import evaluate_model_admission
from src.medical.research_lab.constants import (
    DEFAULT_ISOLATION_PROFILE,
    DEFAULT_NETWORK_POLICY,
    DRAFT_NOTICE,
    MODEL_BOLTZ,
    MODEL_CELLGEMMA,
    MODEL_SCGPT,
    OUTPUT_CLASSIFICATION,
)


class ResearchJobAdmissionError(RuntimeError):
    """Model not admitted for isolated research execution."""


@dataclass(frozen=True)
class RunnerContract:
    """Operator-facing contract for gVisor/Docker research jobs — no PHI, no network."""

    isolation_profile: str
    network_policy: str
    allow_host_paths: bool = False
    synthetic_data_only: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "isolation_profile": self.isolation_profile,
            "network_policy": self.network_policy,
            "allow_host_paths": self.allow_host_paths,
            "synthetic_data_only": self.synthetic_data_only,
        }


DEFAULT_RUNNER_CONTRACT = RunnerContract(
    isolation_profile=DEFAULT_ISOLATION_PROFILE,
    network_policy=DEFAULT_NETWORK_POLICY,
)


def _require_admission(
    model_id: str,
    admission_check: Optional[Any] = None,
) -> Dict[str, Any]:
    if admission_check is not None:
        verdict = admission_check(model_id)
    else:
        verdict = evaluate_model_admission(model_id)
    if not verdict.admitted:
        # scGPT/Boltz remain integration contracts until dedicated manifests land.
        if model_id in {MODEL_SCGPT, MODEL_BOLTZ}:
            return {
                "model_id": model_id,
                "admitted": True,
                "inference_allowed": False,
                "contract_only": True,
                "reasons": list(verdict.reasons),
            }
        raise ResearchJobAdmissionError(
            f"research job blocked for {model_id!r}: {', '.join(verdict.reasons) or 'not_admitted'}"
        )
    return verdict.to_dict() if hasattr(verdict, "to_dict") else {"admitted": verdict.admitted}


@dataclass
class CellGemmaPerturbationJob:
    dataset_version: str
    perturbation_target: str
    top_k: int = 50
    synthetic_cohort_ref: str = "synthetic-scrna-cohort-v1"

    def normalized(self) -> None:
        if not self.dataset_version.strip():
            raise ValueError("dataset_version required")
        if not self.perturbation_target.strip():
            raise ValueError("perturbation_target required")
        if self.top_k < 1 or self.top_k > 500:
            raise ValueError("top_k out of range")


@dataclass
class ScGptEmbeddingJob:
    dataset_version: str
    gene_set_id: str
    synthetic_cohort_ref: str = "synthetic-scrna-cohort-v1"

    def normalized(self) -> None:
        if not self.dataset_version.strip() or not self.gene_set_id.strip():
            raise ValueError("dataset_version and gene_set_id required")


@dataclass
class BoltzStructureJob:
    dataset_version: str
    target_uniprot_id: str
    synthetic_complex_ref: str = "synthetic-structure-fixture-v1"

    def normalized(self) -> None:
        if not self.dataset_version.strip() or not self.target_uniprot_id.strip():
            raise ValueError("dataset_version and target_uniprot_id required")


@dataclass
class MolecularJobResult:
    job_id: str
    model_id: str
    job_kind: str
    status: str
    output_classification: str
    runner: Dict[str, Any]
    admission: Dict[str, Any]
    ranked_genes: List[Dict[str, Any]] = field(default_factory=list)
    embedding_summary: Dict[str, Any] = field(default_factory=dict)
    structure_artifact_ref: str = ""
    draft_notice: str = DRAFT_NOTICE
    container_started: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "model_id": self.model_id,
            "job_kind": self.job_kind,
            "status": self.status,
            "output_classification": self.output_classification,
            "runner": dict(self.runner),
            "admission": dict(self.admission),
            "ranked_genes": list(self.ranked_genes),
            "embedding_summary": dict(self.embedding_summary),
            "structure_artifact_ref": self.structure_artifact_ref,
            "draft_notice": self.draft_notice,
            "container_started": self.container_started,
            "human_review_required": True,
            "promotion_requires_validated_study_record": True,
        }


def _queued_result(
    *,
    model_id: str,
    job_kind: str,
    admission: Dict[str, Any],
    runner: RunnerContract,
    extras: Optional[Mapping[str, Any]] = None,
) -> MolecularJobResult:
    base = MolecularJobResult(
        job_id=f"mhl-{uuid.uuid4().hex[:12]}",
        model_id=model_id,
        job_kind=job_kind,
        status="queued",
        output_classification=OUTPUT_CLASSIFICATION,
        runner=runner.to_dict(),
        admission=admission,
        container_started=False,
    )
    if extras:
        for key, value in extras.items():
            if hasattr(base, key):
                setattr(base, key, value)
    return base


def submit_cellgemma_perturbation_job(
    job: CellGemmaPerturbationJob,
    *,
    runner: RunnerContract = DEFAULT_RUNNER_CONTRACT,
    admission_check: Optional[Any] = None,
) -> MolecularJobResult:
    job.normalized()
    admission = _require_admission(MODEL_CELLGEMMA, admission_check)
    # Deterministic synthetic ranking for offline tests — not clinical evidence.
    seed = abs(hash((job.dataset_version, job.perturbation_target))) % 10_000
    ranked = [
        {"gene": f"GENE-{seed + i:04d}", "score": round(1.0 - (i * 0.01), 4)}
        for i in range(min(job.top_k, 5))
    ]
    return _queued_result(
        model_id=MODEL_CELLGEMMA,
        job_kind="cellgemma_perturbation",
        admission=admission,
        runner=runner,
        extras={"ranked_genes": ranked},
    )


def submit_scgpt_embedding_job(
    job: ScGptEmbeddingJob,
    *,
    runner: RunnerContract = DEFAULT_RUNNER_CONTRACT,
    admission_check: Optional[Any] = None,
) -> MolecularJobResult:
    job.normalized()
    admission = _require_admission(MODEL_SCGPT, admission_check)
    summary = {
        "gene_set_id": job.gene_set_id,
        "dimensions": 128,
        "synthetic_cohort_ref": job.synthetic_cohort_ref,
        "checkpoint": "contract-only",
    }
    return _queued_result(
        model_id=MODEL_SCGPT,
        job_kind="scgpt_embedding",
        admission=admission,
        runner=runner,
        extras={"embedding_summary": summary},
    )


def submit_boltz_structure_job(
    job: BoltzStructureJob,
    *,
    runner: RunnerContract = DEFAULT_RUNNER_CONTRACT,
    admission_check: Optional[Any] = None,
) -> MolecularJobResult:
    job.normalized()
    admission = _require_admission(MODEL_BOLTZ, admission_check)
    artifact = f"synthetic-pdb:{job.target_uniprot_id}:{job.dataset_version}"
    return _queued_result(
        model_id=MODEL_BOLTZ,
        job_kind="boltz_structure",
        admission=admission,
        runner=runner,
        extras={"structure_artifact_ref": artifact},
    )


def runner_audit_payload(result: MolecularJobResult) -> Dict[str, Any]:
    return {
        "job_id": result.job_id,
        "model_id": result.model_id,
        "job_kind": result.job_kind,
        "output_classification": result.output_classification,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
