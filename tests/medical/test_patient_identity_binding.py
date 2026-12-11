"""Patient identity binding — cross-site reuse, conflicts, correction, and chart disclosure."""

from __future__ import annotations

import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.medical.pet.errors import MedxPetForbiddenError, MedxPetNotFoundError, MedxPetStaleWriteError
from src.medical.pet.identity_binding.fixtures import (
    INTERNAL_PATIENT_ALICE,
    INTERNAL_PATIENT_BOB,
    SYNTHETIC_TENANT,
    alice_feed_a_key,
    alice_feed_b_key,
    evidence_for,
    site_a_key,
    site_b_key,
)
from src.medical.pet.identity_binding.service import PatientIdentityBindingService
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime, PatientEvidenceStore
from src.medical.workflow.store import MedxWorkflowStore


@pytest.fixture
def stack() -> tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]:
    tmp = tempfile.mkdtemp()
    db = Path(tmp) / "pet.db"
    workflow_db = Path(tmp) / "workflow.db"
    pet_store = PatientEvidenceStore(db)
    svc = PatientIdentityBindingService(evidence_store=pet_store)
    pet_svc = PatientEvidenceService(pet_store)
    wf = MedxWorkflowStore(str(workflow_db))
    return svc, pet_svc, wf


def _principal(*patients: str) -> MedxPrincipal:
    return MedxPrincipal(
        tenant_id=SYNTHETIC_TENANT,
        actor_id="test-actor",
        allowed_patient_ids=frozenset(patients),
        role="clinician",
    )


def test_cross_site_same_mrn_isolated_bindings(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE, INTERNAL_PATIENT_BOB)
    full_evidence = evidence_for("Alice", "Jones")
    r_a = svc.propose_mapping(
        pr,
        identity_key=site_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=full_evidence,
        authoritative=True,
    )
    r_b = svc.propose_mapping(
        pr,
        identity_key=site_b_key(),
        internal_patient_id=INTERNAL_PATIENT_BOB,
        evidence=evidence_for("Bob", "Smith"),
        authoritative=True,
    )
    assert r_a["outcome"] == "confirmed"
    assert r_b["outcome"] == "confirmed"
    from src.medical.pet.identity_binding.models import SourcePatientIdentityKey

    assert (
        svc.binding_store.resolve_confirmed_internal_patient(
            SourcePatientIdentityKey(**site_a_key())  # type: ignore[arg-type]
        )
        == INTERNAL_PATIENT_ALICE
    )


def test_insufficient_evidence_pending_restricted_queue(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE)
    weak = {"given_name_hash": "abc"}
    out = svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=weak,
    )
    assert out["outcome"] == "pending"
    assert out["restricted_evidence_id"]
    queue = svc.identity_review_queue(pr)
    assert len(queue) >= 1
    assert queue[0]["scope_state"] == "restricted"
    assert "birth_date" not in queue[0]["payload"] or queue[0]["payload"].get("birth_date") in (None, "")


def test_conflict_when_second_patient_claims_confirmed_source(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE, INTERNAL_PATIENT_BOB)
    key = alice_feed_a_key()
    svc.propose_mapping(
        pr,
        identity_key=key,
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
        authoritative=True,
    )
    conflict = svc.propose_mapping(
        pr,
        identity_key=key,
        internal_patient_id=INTERNAL_PATIENT_BOB,
        evidence=evidence_for("Bob", "Wrong"),
        authoritative=True,
    )
    assert conflict["outcome"] == "conflict"
    assert conflict["conflict_id"]


def test_confirm_binding_resolves_conflict(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE, INTERNAL_PATIENT_BOB)
    key = alice_feed_a_key()
    first = svc.propose_mapping(
        pr,
        identity_key=key,
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
        authoritative=True,
    )
    second = svc.propose_mapping(
        pr,
        identity_key=key,
        internal_patient_id=INTERNAL_PATIENT_BOB,
        evidence=evidence_for("Bob", "Wrong"),
        authoritative=True,
    )
    pending = second["pending_mapping"]
    confirmed = svc.confirm_binding(
        pr,
        mapping_version_id=pending["mapping_version_id"],
        expected_version=pending["version"],
        reviewer_id="mpi-reviewer-1",
    )
    assert confirmed["mapping"]["status"] == "confirmed"
    assert confirmed["mapping"]["internal_patient_id"] == INTERNAL_PATIENT_BOB
    # Original mapping remains in audit history but is superseded in decision trail.
    audit = svc.audit_explanation(pending["identity_key_id"])
    assert len(audit["mapping_versions"]) >= 2


def test_dual_source_identities_one_patient(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE)
    ev = evidence_for("Alice", "Jones")
    svc.propose_mapping(pr, identity_key=alice_feed_a_key(), internal_patient_id=INTERNAL_PATIENT_ALICE, evidence=ev, authoritative=True)
    svc.propose_mapping(pr, identity_key=alice_feed_b_key(), internal_patient_id=INTERNAL_PATIENT_ALICE, evidence=ev, authoritative=True)
    bindings = svc.binding_store.bindings_for_internal_patient(SYNTHETIC_TENANT, INTERNAL_PATIENT_ALICE)
    assert len(bindings) == 2


def test_correction_invalidates_prior_patient_chart_and_queues_reprocess(
    stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore],
) -> None:
    svc, pet_svc, _wf = stack
    pr = _principal(INTERNAL_PATIENT_ALICE, INTERNAL_PATIENT_BOB)
    key = alice_feed_a_key()
    proposed = svc.propose_mapping(
        pr,
        identity_key=key,
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
        authoritative=True,
    )
    mapping_id = proposed["mapping"]["mapping_version_id"]
    version = proposed["mapping"]["version"]

    # Clinical evidence ingested under mistaken binding.
    pet_svc.intake(
        pr,
        patient_id=INTERNAL_PATIENT_ALICE,
        source_namespace=key["source_namespace"],
        resource_type="Observation",
        upstream_id="obs-_hba1c_wrong_bind",
        payload={"loinc": "4548-4", "value": 7.1},
        upstream_version="v1",
        clinical_time=ClinicalTime("2026-01-01", "date", False),
    )
    pet_svc.intake(
        pr,
        patient_id=INTERNAL_PATIENT_BOB,
        source_namespace=site_b_key()["source_namespace"],
        resource_type="Observation",
        upstream_id="obs-bob-only",
        payload={"loinc": "2160-0", "value": 1.0},
        upstream_version="v1",
    )

    # Source correction: identifier actually belongs to Bob.
    corrected = svc.correct_binding(
        pr,
        mapping_version_id=mapping_id,
        expected_version=version,
        reviewer_id="mpi-reviewer-correct",
        correction_internal_patient_id=INTERNAL_PATIENT_BOB,
    )
    assert corrected["new_mapping"]["internal_patient_id"] == INTERNAL_PATIENT_BOB
    assert corrected["reprocess_items"]

    alice_chart = svc.patient_authorized_chart(pr, internal_patient_id=INTERNAL_PATIENT_ALICE)
    bob_chart = svc.patient_authorized_chart(pr, internal_patient_id=INTERNAL_PATIENT_BOB)
    assert all(e.get("upstream_id") != "obs-_hba1c_wrong_bind" for e in alice_chart["evidence"])
    assert len(bob_chart["evidence"]) >= 1

    audit = svc.audit_explanation(proposed["mapping"]["identity_key_id"])
    assert any(d["action"] == "correct" for d in audit["decisions"])


def test_stale_expected_version_rejected(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE)
    proposed = svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
    )
    mid = proposed["mapping"]["mapping_version_id"]
    with pytest.raises(MedxPetStaleWriteError):
        svc.confirm_binding(
            pr,
            mapping_version_id=mid,
            expected_version=999,
            reviewer_id="r1",
        )


def test_access_revoked_for_wrong_patient_scope(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr_alice = _principal(INTERNAL_PATIENT_ALICE)
    pr_bob_only = _principal(INTERNAL_PATIENT_BOB)
    proposed = svc.propose_mapping(
        pr_alice,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
    )
    with pytest.raises(MedxPetForbiddenError):
        svc.confirm_binding(
            pr_bob_only,
            mapping_version_id=proposed["mapping"]["mapping_version_id"],
            expected_version=proposed["mapping"]["version"],
            reviewer_id="r1",
        )


def test_duplicate_delivery_idempotent_intake_resolve(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE)
    ev = evidence_for("Alice", "Jones")
    svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=ev,
        authoritative=True,
        intake_key="dup-key-1",
    )
    first_resolve = svc.resolve_for_intake(
        pr,
        identity_key=alice_feed_a_key(),
        proposed_internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=ev,
        intake_key="dup-key-1",
    )
    second_resolve = svc.resolve_for_intake(
        pr,
        identity_key=alice_feed_a_key(),
        proposed_internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=ev,
        intake_key="dup-key-1",
    )
    assert first_resolve["intake_state"] == "confirmed"
    assert second_resolve["intake_state"] == "confirmed"
    assert first_resolve["resolved_patient_id"] == second_resolve["resolved_patient_id"]


def test_simultaneous_confirm_one_wins(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE)
    proposed = svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
    )
    mid = proposed["mapping"]["mapping_version_id"]
    ver = proposed["mapping"]["version"]

    def _confirm() -> dict | None:
        try:
            return svc.confirm_binding(
                pr, mapping_version_id=mid, expected_version=ver, reviewer_id="parallel"
            )
        except (MedxPetStaleWriteError, MedxPetNotFoundError):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _confirm(), range(2)))
    confirmed = [r for r in results if r and r.get("mapping", {}).get("status") == "confirmed"]
    assert len(confirmed) >= 1


def test_retry_after_interrupted_reprocessing(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE, INTERNAL_PATIENT_BOB)
    proposed = svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
        authoritative=True,
    )
    corrected = svc.correct_binding(
        pr,
        mapping_version_id=proposed["mapping"]["mapping_version_id"],
        expected_version=proposed["mapping"]["version"],
        reviewer_id="corr",
        correction_internal_patient_id=INTERNAL_PATIENT_BOB,
    )
    item_id = corrected["reprocess_items"][0]["reprocess_id"]
    svc.binding_store.advance_reprocess(item_id, state="failed")
    resumed = svc.retry_interrupted_reprocessing(INTERNAL_PATIENT_ALICE)
    assert resumed
    assert resumed[-1]["state"] == "complete"


def test_reviewer_view_withholds_cross_patient_disclosure(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE, INTERNAL_PATIENT_BOB)
    proposed = svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
    )
    view = svc.reviewer_view(pr, mapping_version_id=proposed["mapping"]["mapping_version_id"])
    assert view["evidence_disclosure"]["cross_patient_evidence_withheld"] is True
    assert "proposed_mapping" in view


def test_resolve_for_intake_pending_then_confirmed(stack: tuple[PatientIdentityBindingService, PatientEvidenceService, MedxWorkflowStore]) -> None:
    svc, _, _ = stack
    pr = _principal(INTERNAL_PATIENT_ALICE)
    pending = svc.resolve_for_intake(
        pr,
        identity_key=alice_feed_a_key(),
        proposed_internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence={"given_name_hash": "only"},
    )
    assert pending["intake_state"] == "pending_identity"
    full = svc.propose_mapping(
        pr,
        identity_key=alice_feed_a_key(),
        internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
        authoritative=True,
    )
    svc.confirm_binding(
        pr,
        mapping_version_id=full["mapping"]["mapping_version_id"],
        expected_version=full["mapping"]["version"],
        reviewer_id="r1",
    )
    resolved = svc.resolve_for_intake(
        pr,
        identity_key=alice_feed_a_key(),
        proposed_internal_patient_id=INTERNAL_PATIENT_ALICE,
        evidence=evidence_for("Alice", "Jones"),
    )
    assert resolved["intake_state"] == "confirmed"
    assert resolved["resolved_patient_id"] == INTERNAL_PATIENT_ALICE
