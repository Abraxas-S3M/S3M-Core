"""Synthetic radiology amendment batch — two-source nodule measurement discrepancy."""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Tuple

from src.medical.handoff.claim_types import EvidenceLocator, MedxStructuredClaimType, StructuredClaim
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION,
    SpecialistProducerContract,
    validate_producer_contract,
)
from src.medical.handoff.validated_output import materialize_validated_output


SYNTHETIC_BATCH_ID = "batch-synthetic-radiology-amendment-001"
SYNTHETIC_PATIENT = "patient-syn-radiology-06"
CHECKPOINT = "cp-radiology-amendment-v2"


def _rev_key(tenant: str, source_id: str, opaque: str, sha: str) -> str:
    raw = f"{tenant}|{source_id}|{opaque}|{sha}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def build_synthetic_radiology_amendment_batch(
    *,
    tenant_id: str = "tenant-a",
) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
    """
    Two producers, two sources (CT report vs RIS measurement), material amendment on follow-up.
    Returns validated output dicts, snapshot revision keys, and task-required subjects.
    """
    report_sha = "aa" * 32
    ris_sha = "bb" * 32
    report_rev = _rev_key(tenant_id, "synthetic-radiology-pacs", "report-v2-amended", report_sha)
    ris_rev = _rev_key(tenant_id, "synthetic-ris-measurement", "meas-v1", ris_sha)

    report_impression = (
        "SYNTHETIC — Stable 6 mm right upper lobe nodule. Recommend 3-month CT follow-up "
        "(amended from 6-month plan)."
    )
    ris_assertion = "SYNTHETIC — RIS caliper nodule 8 mm RUL (independent measurement feed)."

    loc_report = EvidenceLocator(
        source_id="synthetic-radiology-pacs",
        source_revision_key=report_rev,
        resource_type="DiagnosticReport",
        resource_id="img-report-ct-chest-001",
        path="DiagnosticReport/img-report-ct-chest-001/impression",
        passage_field="impression",
        span_start=0,
        span_end=len(report_impression),
    )
    loc_ris = EvidenceLocator(
        source_id="synthetic-ris-measurement",
        source_revision_key=ris_rev,
        resource_type="Observation",
        resource_id="obs-nodule-caliper-001",
        path="Observation/obs-nodule-caliper-001",
        passage_field="value",
        span_start=0,
        span_end=len(ris_assertion),
    )

    claims_a: List[StructuredClaim] = [
        StructuredClaim(
            claim_id="claim-a-size",
            claim_type=MedxStructuredClaimType.MEASUREMENT_QUANTITY,
            subject="RUL_nodule_diameter",
            producer_id="specialist.radiology.report_reader",
            producer_version="2.1.0",
            locator=loc_report,
            assertion_text="Report text cites 6 mm RUL nodule.",
            observed_value={"value": 6, "unit": "mm"},
            method="report_text",
            citations=[loc_report.path],
            confidence=0.82,
        ),
        StructuredClaim(
            claim_id="claim-a-interval",
            claim_type=MedxStructuredClaimType.FOLLOW_UP_INTERVAL,
            subject="RUL_nodule_ct_follow_up",
            producer_id="specialist.radiology.report_reader",
            producer_version="2.1.0",
            locator=loc_report,
            assertion_text="Amended recommendation: 3-month CT follow-up.",
            observed_value={"value": 3, "unit": "months"},
            citations=[loc_report.path],
            confidence=0.79,
        ),
    ]
    claims_b: List[StructuredClaim] = [
        StructuredClaim(
            claim_id="claim-b-size",
            claim_type=MedxStructuredClaimType.MEASUREMENT_QUANTITY,
            subject="RUL_nodule_diameter",
            producer_id="specialist.radiology.ris_caliper",
            producer_version="1.4.2",
            locator=loc_ris,
            assertion_text=ris_assertion,
            observed_value={"value": 8, "unit": "mm"},
            method="caliper",
            citations=[loc_ris.path],
            confidence=0.91,
        ),
        StructuredClaim(
            claim_id="claim-b-interval-shared",
            claim_type=MedxStructuredClaimType.FOLLOW_UP_INTERVAL,
            subject="RUL_nodule_ct_follow_up",
            producer_id="specialist.radiology.ris_caliper",
            producer_version="1.4.2",
            locator=loc_report,
            assertion_text="Derived follow-up interval 3 months from amended report (same source as producer A).",
            observed_value={"value": 3, "unit": "months"},
            citations=[loc_report.path],
            confidence=0.55,
        ),
    ]

    snapshot_keys = [report_rev, ris_rev]
    task_subjects = ["RUL_nodule_diameter", "RUL_nodule_ct_follow_up"]

    def _contract(producer_id: str, version: str, claims: List[StructuredClaim]) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "contract_version": CONTRACT_VERSION,
            "bounded_task": "radiology_amendment_arbitration_batch",
            "purpose": "synthetic_two_source_measurement_discrepancy",
            "tenant_id": tenant_id,
            "patient_id": SYNTHETIC_PATIENT,
            "evidence_snapshot_id": "snap-radiology-amendment",
            "authorized_evidence_snapshot": {
                "synthetic_only": True,
                "source_revision_keys": snapshot_keys,
                "task_required_subjects": task_subjects,
            },
            "producer_id": producer_id,
            "producer_version": version,
            "candidate_findings": [],
            "citation_edges": [],
            "source_anchors": [],
            "structured_claims": [c.to_dict() for c in claims],
        }
        return body

    out_a = materialize_validated_output(
        _minimal_contract(_contract("specialist.radiology.report_reader", "2.1.0", claims_a)),
        structured_claims=claims_a,
        output_id="out-producer-a",
    )
    out_b = materialize_validated_output(
        _minimal_contract(_contract("specialist.radiology.ris_caliper", "1.4.2", claims_b)),
        structured_claims=claims_b,
        output_id="out-producer-b",
    )
    return [out_a.to_dict(), out_b.to_dict()], snapshot_keys, task_subjects


def _minimal_contract(body: Dict[str, Any]) -> SpecialistProducerContract:
    return SpecialistProducerContract(
        contract_version=str(body["contract_version"]),
        bounded_task=str(body["bounded_task"]),
        purpose=str(body["purpose"]),
        tenant_id=str(body["tenant_id"]),
        patient_id=str(body["patient_id"]),
        evidence_snapshot_id=str(body["evidence_snapshot_id"]),
        authorized_evidence_snapshot=dict(body["authorized_evidence_snapshot"]),
        producer_id=str(body["producer_id"]),
        producer_version=str(body["producer_version"]),
    )