"""Workflow finding, citation, and review repository tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.pet.errors import MedxPetConflictError, MedxPetForbiddenError, MedxPetStaleWriteError
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import PatientEvidenceStore
from src.medical.workflow.citation import span_fingerprint, verify_text_span_citation
from src.medical.workflow.repository import WorkflowRepository


def _bundle(tmp_path: Path) -> tuple[PatientEvidenceService, WorkflowRepository, MedxPrincipal]:
    store = PatientEvidenceStore(tmp_path / "wf.db")
    svc = PatientEvidenceService(store)
    pr = MedxPrincipal.demo(tenant_id="tenant-1", patient_id="patient-1")
    return svc, WorkflowRepository(store), pr


def test_unicode_citation_resolution(tmp_path: Path) -> None:
    text = "café 🫁 nodule"
    payload = {"body": text}
    start = text.index("🫁")
    end = start + len("🫁")
    fp = span_fingerprint(text, start=start, end=end)
    ok = verify_text_span_citation(payload, passage_field="body", start=start, end=end, claimed_fingerprint=fp)
    assert ok.valid is True
    bad = verify_text_span_citation(payload, passage_field="body", start=start, end=end, claimed_fingerprint="00")
    assert bad.valid is False
    assert bad.code == "fingerprint_mismatch"


def test_wrong_fingerprint_rejected_on_edge_create(tmp_path: Path) -> None:
    svc, repo, pr = _bundle(tmp_path)
    intake = svc.intake(
        pr,
        patient_id="patient-1",
        source_namespace="rad",
        resource_type="Report",
        upstream_id="1",
        payload={"body": "hello"},
        upstream_version="v1",
    )
    with pytest.raises(MedxPetConflictError):
        repo.create_finding_with_revision(
            tenant_id=pr.tenant_id,
            patient_id="patient-1",
            finding_id="f1",
            finding_kind="clinical",
            claim_type="test",
            claim={"s": 1},
            producer_id="p",
            producer_version="1",
            scope={},
            policy_version="pol-1",
            lifecycle_state="pending_review",
            edges=[
                {
                    "evidence_revision_id": str(intake.revision_id),
                    "relationship": "supporting",
                    "locator": {"kind": "text_span", "passage_field": "body", "start": 0, "end": 5},
                    "verification_fingerprint": "deadbeef",
                }
            ],
        )


def test_stale_review_after_revision_change(tmp_path: Path) -> None:
    svc, repo, pr = _bundle(tmp_path)
    intake = svc.intake(
        pr,
        patient_id="patient-1",
        source_namespace="rad",
        resource_type="Report",
        upstream_id="1",
        payload={"body": "follow-up soon"},
        upstream_version="v1",
    )
    body = "follow-up soon"
    fp = span_fingerprint(body, start=0, end=5)
    created = repo.create_finding_with_revision(
        tenant_id=pr.tenant_id,
        patient_id="patient-1",
        finding_id="f-stale",
        finding_kind="clinical",
        claim_type="c",
        claim={"k": "v"},
        producer_id="seed",
        producer_version="1",
        scope={},
        policy_version="pol",
        lifecycle_state="pending_review",
        edges=[
            {
                "evidence_revision_id": str(intake.revision_id),
                "relationship": "supporting",
                "locator": {"kind": "text_span", "passage_field": "body", "start": 0, "end": 5},
                "verification_fingerprint": fp,
            }
        ],
    )
    rev_id = created["revision_id"]
    repo.append_review(
        tenant_id=pr.tenant_id,
        finding_id="f-stale",
        expected_revision_id=rev_id,
        actor_id="doc",
        decision="corrected",
        reason="typo",
        evidence_viewed=[str(intake.revision_id)],
    )
    with pytest.raises(MedxPetStaleWriteError):
        repo.append_review(
            tenant_id=pr.tenant_id,
            finding_id="f-stale",
            expected_revision_id=rev_id,
            actor_id="doc",
            decision="accepted",
            reason=None,
            evidence_viewed=[str(intake.revision_id)],
        )


def test_cross_tenant_evidence_link_denied(tmp_path: Path) -> None:
    store = PatientEvidenceStore(tmp_path / "x.db")
    svc = PatientEvidenceService(store)
    pr_a = MedxPrincipal.demo(tenant_id="ta", patient_id="pa")
    pr_b = MedxPrincipal.demo(tenant_id="tb", patient_id="pb")
    ev = svc.intake(
        pr_a,
        patient_id="pa",
        source_namespace="ns",
        resource_type="R",
        upstream_id="1",
        payload={"body": "x"},
        upstream_version="v1",
    )
    repo_b = WorkflowRepository(store)
    with pytest.raises(MedxPetConflictError):
        repo_b.create_finding_with_revision(
            tenant_id=pr_b.tenant_id,
            patient_id="pb",
            finding_id="f-x",
            finding_kind="clinical",
            claim_type="c",
            claim={},
            producer_id="p",
            producer_version="1",
            scope={},
            policy_version="pol",
            lifecycle_state="pending_review",
            edges=[
                {
                    "evidence_revision_id": str(ev.revision_id),
                    "relationship": "supporting",
                    "locator": {"kind": "field", "json_pointer": "/body"},
                    "verification_fingerprint": "fp",
                    "require_valid_citation": False,
                }
            ],
        )


def test_replayed_review_idempotent_conflict(tmp_path: Path) -> None:
    svc, repo, pr = _bundle(tmp_path)
    intake = svc.intake(
        pr,
        patient_id="patient-1",
        source_namespace="rad",
        resource_type="Report",
        upstream_id="1",
        payload={"body": "text"},
        upstream_version="v1",
    )
    created = repo.create_finding_with_revision(
        tenant_id=pr.tenant_id,
        patient_id="patient-1",
        finding_id="f-replay",
        finding_kind="clinical",
        claim_type="c",
        claim={"a": 1},
        producer_id="seed",
        producer_version="1",
        scope={},
        policy_version="pol",
        lifecycle_state="pending_review",
        edges=[
            {
                "evidence_revision_id": str(intake.revision_id),
                "relationship": "supporting",
                "locator": {"kind": "field", "json_pointer": "/body"},
                "verification_fingerprint": "fp",
                "require_valid_citation": False,
            }
        ],
    )
    rev = created["revision_id"]
    repo.append_review(
        tenant_id=pr.tenant_id,
        finding_id="f-replay",
        expected_revision_id=rev,
        actor_id="clin",
        decision="accepted",
        reason=None,
        evidence_viewed=[str(intake.revision_id)],
    )
    with pytest.raises(MedxPetConflictError):
        repo.append_review(
            tenant_id=pr.tenant_id,
            finding_id="f-replay",
            expected_revision_id=rev,
            actor_id="clin",
            decision="accepted",
            reason=None,
            evidence_viewed=[str(intake.revision_id)],
        )
