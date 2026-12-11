"""MONAI sandbox admission gate and output labeling (MX-25)."""

from __future__ import annotations

import pytest

from src.medical.admission import AdmissionVerdict
from src.medical.imaging.monai_sandbox import (
    MonaiSandboxAdmissionError,
    MonaiSandboxConfig,
    MonaiSandboxJobRequest,
    submit_monai_sandbox_job,
)


def _admitted(_model_id: str) -> AdmissionVerdict:
    return AdmissionVerdict(model_id=_model_id, admitted=True, inference_allowed=True, reasons=[])


def _blocked(_model_id: str) -> AdmissionVerdict:
    return AdmissionVerdict(
        model_id=_model_id,
        admitted=False,
        inference_allowed=False,
        reasons=["synthetic_test_block"],
    )


def test_monai_job_blocked_unless_admitted() -> None:
    request = MonaiSandboxJobRequest(
        bundle_model_id="monai_synthetic_ct_bundle",
        study_instance_uids=["1.2.3"],
    )
    with pytest.raises(MonaiSandboxAdmissionError, match="blocked"):
        submit_monai_sandbox_job(request, admission_check=_blocked)

    result = submit_monai_sandbox_job(
        request,
        admission_check=_admitted,
        config=MonaiSandboxConfig(
            default_bundle_model_id="monai_synthetic_ct_bundle",
            container_image="medx/monai-sandbox:synthetic",
        ),
    )
    assert result.status == "queued"
    assert result.output_classification == "research_validation"
    assert result.display_as_clinical_finding is False


def test_monai_validation_mode_still_not_silent_clinical_finding() -> None:
    request = MonaiSandboxJobRequest(
        bundle_model_id="monai_synthetic_ct_bundle",
        study_instance_uids=["1.2.3"],
        validation_mode=True,
    )
    result = submit_monai_sandbox_job(
        request,
        admission_check=_admitted,
        config=MonaiSandboxConfig(
            default_bundle_model_id="monai_synthetic_ct_bundle",
            container_image="medx/monai-sandbox:synthetic",
        ),
    )
    assert result.validation_mode is True
    assert result.output_classification == "validation_rehearsal"
    assert result.display_as_clinical_finding is True
    assert "DRAFT" in result.draft_notice
