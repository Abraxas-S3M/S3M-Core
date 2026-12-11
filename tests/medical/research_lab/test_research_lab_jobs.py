"""CellGemma, scGPT, and Boltz job contracts — admission and runner isolation."""

from __future__ import annotations

import pytest

from src.medical.admission import AdmissionVerdict
from src.medical.research_lab.contracts import (
    BoltzStructureJob,
    CellGemmaPerturbationJob,
    ResearchJobAdmissionError,
    RunnerContract,
    ScGptEmbeddingJob,
    submit_boltz_structure_job,
    submit_cellgemma_perturbation_job,
    submit_scgpt_embedding_job,
)
from src.medical.research_lab.constants import OUTPUT_CLASSIFICATION


def _admitted(model_id: str) -> AdmissionVerdict:
    return AdmissionVerdict(model_id=model_id, admitted=True, inference_allowed=False, reasons=[])


def _blocked(model_id: str) -> AdmissionVerdict:
    return AdmissionVerdict(
        model_id=model_id,
        admitted=False,
        inference_allowed=False,
        reasons=["synthetic_test_block"],
    )


def test_cellgemma_job_queued_with_runner_contract() -> None:
    result = submit_cellgemma_perturbation_job(
        CellGemmaPerturbationJob(dataset_version="synthetic-v1", perturbation_target="GENE-TEST"),
        admission_check=_admitted,
        runner=RunnerContract(isolation_profile="gvisor-operator", network_policy="egress_deny_all"),
    )
    assert result.status == "queued"
    assert result.output_classification == OUTPUT_CLASSIFICATION
    assert result.runner["network_policy"] == "egress_deny_all"
    assert result.ranked_genes
    assert "DRAFT" in result.draft_notice


def test_cellgemma_blocked_when_not_admitted() -> None:
    with pytest.raises(ResearchJobAdmissionError, match="blocked"):
        submit_cellgemma_perturbation_job(
            CellGemmaPerturbationJob(dataset_version="synthetic-v1", perturbation_target="GENE-TEST"),
            admission_check=_blocked,
        )


def test_scgpt_and_boltz_contract_jobs() -> None:
    scgpt = submit_scgpt_embedding_job(
        ScGptEmbeddingJob(dataset_version="embed-v1", gene_set_id="gs-001"),
        admission_check=_blocked,
    )
    assert scgpt.model_id == "scgpt"
    assert scgpt.embedding_summary["gene_set_id"] == "gs-001"

    boltz = submit_boltz_structure_job(
        BoltzStructureJob(dataset_version="struct-v1", target_uniprot_id="P12345"),
        admission_check=_blocked,
    )
    assert boltz.structure_artifact_ref.startswith("synthetic-pdb:")
