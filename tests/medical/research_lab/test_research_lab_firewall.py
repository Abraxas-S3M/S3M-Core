"""Care firewall — research_lab outputs cannot bind to clinical surfaces."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.medical.patient_companion.views import patient_companion_home
from src.medical.reports.models import ReportFact
from src.medical.research_lab.care_interfaces import (
    CdsCardDraft,
    PatientViewPayload,
    PrecisionRouteInput,
    ReportCareInput,
    reject_research_output_ref,
)
from src.medical.research_lab.firewall import (
    CareSurface,
    ResearchLabFirewallError,
    ResearchLabOutputRef,
    assert_care_safe_payload,
    strip_research_keys_from_view,
)


def test_scan_blocks_research_keys() -> None:
    with pytest.raises(ResearchLabFirewallError):
        assert_care_safe_payload(
            {"patient_ref": "synthetic-1", "research_lab_output_id": "rlab-out-abc"},
            surface=CareSurface.PATIENT_VIEW,
        )


def test_precision_route_input_rejects_leakage() -> None:
    with pytest.raises(ValidationError):
        PrecisionRouteInput.model_validate(
            {"patient_ref": "p1", "molecular_hypothesis_ref": "rlab-out-1"}
        )
    route = PrecisionRouteInput(patient_ref="synthetic-p1", medication_codes=["rxnorm:123"])
    assert route.patient_ref == "synthetic-p1"


def test_cds_card_rejects_research_evidence() -> None:
    with pytest.raises(ValidationError):
        CdsCardDraft.model_validate(
            {
                "card_id": "cds-1",
                "title": "Interaction",
                "evidence_refs": ["rlab-out-deadbeef"],
            }
        )


def test_report_fact_blocks_research_source_ref() -> None:
    with pytest.raises(ValidationError):
        ReportFact(
            fact_key="gene_rank",
            value="GENE-1",
            category="research_leak",
            source_ref="mhl-job-001",
        )


def test_report_care_input_wrapper() -> None:
    with pytest.raises(ValidationError):
        ReportCareInput(patient_ref="p1", fact_source_refs=["rlab-out-deadbeef"])


def test_typed_output_ref_rejected() -> None:
    ref = ResearchLabOutputRef(
        output_id="rlab-out-1",
        experiment_id="rlab-exp-1",
        manifest_id="manifest-1",
    )
    with pytest.raises(TypeError):
        reject_research_output_ref(ref, surface=CareSurface.CDS_CARD)


def test_patient_view_strips_research_keys() -> None:
    cleaned = strip_research_keys_from_view(
        {
            "patient_id": "demo-p1",
            "research_lab_output_id": "hidden",
            "nested": {"molecular_hypothesis_ref": "drop-me", "keep": "ok"},
        }
    )
    assert "research_lab_output_id" not in cleaned
    assert "molecular_hypothesis_ref" not in cleaned["nested"]
    assert cleaned["nested"]["keep"] == "ok"


def test_patient_companion_home_strips_injected_research_fields() -> None:
    view = patient_companion_home(
        patient_id="demo-p1",
        requests=[],
        responses_by_request={},
        grants=[],
    )
    poisoned = {**view, "research_lab_output_id": "rlab-out-x"}
    cleaned = strip_research_keys_from_view(poisoned)
    assert "research_lab_output_id" not in cleaned
