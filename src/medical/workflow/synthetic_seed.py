"""Deterministic synthetic imaging report and reviewable finding seed for MEDX workflow demos."""

from __future__ import annotations

from typing import Any

from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime
from src.medical.workflow.citation import span_fingerprint
from src.medical.workflow.repository import WorkflowRepository

SYNTHETIC_REPORT_UPSTREAM_ID = "img-report-ct-chest-001"
FINDING_ID = "finding-followup-nodule-001"


def build_imaging_payload() -> dict[str, Any]:
    impression = (
        "SYNTHETIC — No acute cardiopulmonary process. Stable 6 mm right upper lobe nodule."
    )
    follow_up = (
        "SYNTHETIC — Recommend 3-month CT follow-up for indeterminate 6 mm RUL nodule "
        "(report-derived candidate; not a verified source observation)."
    )
    return {
        "resource_type": "DiagnosticReport",
        "synthetic": True,
        "modality": "CT chest",
        "impression": impression,
        "follow_up": follow_up,
        "body": f"IMPRESSION:\n{impression}\n\nFOLLOW-UP:\n{follow_up}",
    }


def seed_synthetic_imaging_workflow(
    *,
    principal: MedxPrincipal,
    patient_id: str,
    evidence_service: PatientEvidenceService,
    workflow_repo: WorkflowRepository,
) -> dict[str, Any]:
    """Stage imaging report evidence and a report-derived finding for clinician review."""
    payload = build_imaging_payload()
    intake = evidence_service.intake(
        principal,
        patient_id=patient_id,
        source_namespace="synthetic-radiology",
        resource_type="DiagnosticReport",
        upstream_id=SYNTHETIC_REPORT_UPSTREAM_ID,
        payload=payload,
        upstream_version="v1",
        clinical_time=ClinicalTime("2026-01-15T10:00:00+00:00", "datetime", False),
    )
    rev = evidence_service.get_revision_for_authorization(principal, revision_id=str(intake.revision_id))
    follow_text = payload["follow_up"]
    impression_text = payload["impression"]
    fu_start = payload["body"].index(follow_text)
    fu_end = fu_start + len(follow_text)
    imp_start = payload["body"].index(impression_text)
    imp_end = imp_start + len(impression_text)

    finding = workflow_repo.create_finding_with_revision(
        tenant_id=principal.tenant_id,
        patient_id=patient_id,
        finding_id=FINDING_ID,
        finding_kind="report_derived_candidate",
        claim_type="imaging_follow_up_recommendation",
        claim={
            "statement": "Schedule 3-month CT for indeterminate RUL nodule",
            "derivation": "report_text",
            "verified_observation": False,
        },
        producer_id="medx-synthetic-seeder",
        producer_version="1.0.0",
        scope={"patient_id": patient_id, "modality": "CT chest"},
        policy_version="medx-clinical-review-2026.01",
        lifecycle_state="pending_review",
        edges=[
            {
                "evidence_revision_id": str(intake.revision_id),
                "relationship": "supporting",
                "locator": {
                    "kind": "text_span",
                    "passage_field": "body",
                    "start": fu_start,
                    "end": fu_end,
                    "offset_unit": "unicode_codepoint",
                },
                "verification_fingerprint": span_fingerprint(payload["body"], start=fu_start, end=fu_end),
            },
            {
                "evidence_revision_id": str(intake.revision_id),
                "relationship": "contextual",
                "locator": {
                    "kind": "text_span",
                    "passage_field": "body",
                    "start": imp_start,
                    "end": imp_end,
                    "offset_unit": "unicode_codepoint",
                },
                "verification_fingerprint": span_fingerprint(payload["body"], start=imp_start, end=imp_end),
            },
        ],
    )
    evidence_service._store.connection.execute(
        """
        INSERT OR REPLACE INTO synthetic_imaging_reports
        (report_id, tenant_id, patient_id, binding_id, headline_revision_id, seeded_finding_id)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        (
            "synthetic-imaging-001",
            principal.tenant_id,
            patient_id,
            int(rev["binding_id"]),
            str(intake.revision_id),
            FINDING_ID,
        ),
    )
    evidence_service._store.connection.commit()
    return {
        "evidence_revision_id": str(intake.revision_id),
        "finding": finding,
        "synthetic_label": "SYNTHETIC_IMAGING_WORKFLOW_SEED",
    }