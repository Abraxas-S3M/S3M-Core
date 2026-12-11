"""Task-router dispatch for imaging follow-up extraction (MX-01)."""

from __future__ import annotations

from src.medical.task_router.producers import (
    DISPATCHABLE_DETERMINISTIC_TASK_IDS,
    dispatch_deterministic_producer,
    produce_extract_imaging_followup_recommendation,
)
from src.medical.task_router.registry import MedxProducerRegistry
from src.medical.task_router.snapshots import TrustedEvidenceSnapshot


def test_followup_task_is_dispatchable() -> None:
    assert "extract_imaging_followup_recommendation" in DISPATCHABLE_DETERMINISTIC_TASK_IDS


def test_followup_deterministic_dispatch_returns_draft_findings() -> None:
    registry = MedxProducerRegistry()
    registration = registry.get("s3m.det.extract_imaging_followup_recommendation")
    assert registration is not None
    snapshot = TrustedEvidenceSnapshot(
        snapshot_id="snap-followup-001",
        tenant_id="tenant-synthetic",
        patient_id="patient-synthetic-001",
        modalities=frozenset({"fhir_diagnostic_report_text"}),
        source_revision_keys=(),
        payload={
            "report_text": (
                "SYNTHETIC CT — NOT FOR CLINICAL USE. "
                "6 mm right upper lobe nodule. Follow-up CT in 3 months per Fleischner."
            ),
        },
    )
    contract = dispatch_deterministic_producer(
        registration,
        snapshot=snapshot,
        purpose="clinician_review_queue",
        task_id="extract_imaging_followup_recommendation",
    )
    assert not contract.abstention_reasons
    assert contract.candidate_findings
    assert "DRAFT" in contract.candidate_findings[0].summary
    assert contract.authorized_evidence_snapshot.get("followup_extraction")

    direct = produce_extract_imaging_followup_recommendation(
        registration=registration,
        snapshot=snapshot,
        purpose="clinician_review_queue",
    )
    assert direct.candidate_findings[0].external_id == contract.candidate_findings[0].external_id
