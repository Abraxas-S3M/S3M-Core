"""Patient Evidence Twin repository semantics — synthetic tenants and ordering."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from src.medical.pet.errors import MedxPetConflictError, MedxPetForbiddenError
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime, PatientEvidenceStore


def _fresh_store(tmp_path: Path) -> PatientEvidenceStore:
    db = tmp_path / "pet.db"
    return PatientEvidenceStore(db)


def test_identical_external_ids_in_two_tenants_isolated(tmp_path: Path) -> None:
    store = _fresh_store(tmp_path)
    svc = PatientEvidenceService(store)
    p1 = MedxPrincipal.demo(tenant_id="tenant-a", patient_id="pat-1")
    p2 = MedxPrincipal.demo(tenant_id="tenant-b", patient_id="pat-2")
    payload = {"value": 1}
    r1 = svc.intake(
        p1,
        patient_id="pat-1",
        source_namespace="ns",
        resource_type="Observation",
        upstream_id="same-upstream",
        payload=payload,
        upstream_version="v1",
    )
    r2 = svc.intake(
        p2,
        patient_id="pat-2",
        source_namespace="ns",
        resource_type="Observation",
        upstream_id="same-upstream",
        payload=payload,
        upstream_version="v1",
    )
    assert r1.revision_id != r2.revision_id
    hist_a = svc.source_history(
        p1, patient_id="pat-1", source_namespace="ns", resource_type="Observation", upstream_id="same-upstream"
    )
    hist_b = svc.source_history(
        p2, patient_id="pat-2", source_namespace="ns", resource_type="Observation", upstream_id="same-upstream"
    )
    assert len(hist_a["revisions"]) == 1
    assert len(hist_b["revisions"]) == 1


def test_patient_reassignment_denied(tmp_path: Path) -> None:
    store = _fresh_store(tmp_path)
    store.bind_source_to_patient(
        tenant_id="t1",
        patient_id="p1",
        source_namespace="ns",
        resource_type="Obs",
        upstream_id="x",
    )
    with pytest.raises(MedxPetForbiddenError):
        store.bind_source_to_patient(
            tenant_id="t1",
            patient_id="p2",
            source_namespace="ns",
            resource_type="Obs",
            upstream_id="x",
        )


def test_same_version_conflict_and_duplicate(tmp_path: Path) -> None:
    store = _fresh_store(tmp_path)
    svc = PatientEvidenceService(store)
    pr = MedxPrincipal.demo(tenant_id="t", patient_id="p")
    first = svc.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Obs",
        upstream_id="id",
        payload={"a": 1},
        upstream_version="v5",
    )
    dup = svc.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Obs",
        upstream_id="id",
        payload={"a": 1},
        upstream_version="v5",
    )
    assert first.outcome == "accepted"
    assert dup.outcome == "duplicate"
    conflict = svc.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Obs",
        upstream_id="id",
        payload={"a": 2},
        upstream_version="v5",
    )
    assert conflict.outcome == "conflicting"


def test_delivery_order_a_c_b_predecessor_resolution(tmp_path: Path) -> None:
    store = _fresh_store(tmp_path)
    svc = PatientEvidenceService(store)
    pr = MedxPrincipal.demo(tenant_id="t", patient_id="p")
    store.register_source_authority(
        tenant_id="t", source_namespace="ns", resource_type="Doc", precedence_rank=10
    )
    a = svc.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Doc",
        upstream_id="chain",
        payload={"label": "A"},
        upstream_version="A",
        clinical_time=ClinicalTime("2026-01-01", "date", False),
    )
    c = svc.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Doc",
        upstream_id="chain",
        payload={"label": "C"},
        upstream_version="C",
        predecessor_upstream_version="B",
        clinical_time=ClinicalTime("2026-03-01", "date", False),
    )
    assert c.outcome == "pending"
    snap_after_c = svc.checkpoint(pr, patient_id="p", commit_seq=int(c.commit_seq or 0))
    assert snap_after_c["evidence"][0]["upstream_version"] == "A"

    b = svc.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Doc",
        upstream_id="chain",
        payload={"label": "B"},
        upstream_version="B",
        clinical_time=ClinicalTime("2026-02-01", "date", False),
    )
    assert b.outcome == "accepted"
    hist = svc.source_history(
        pr, patient_id="p", source_namespace="ns", resource_type="Doc", upstream_id="chain"
    )
    assert hist["head_revision"]["upstream_version"] == "C"
    earlier = svc.checkpoint(pr, patient_id="p", commit_seq=int(c.commit_seq or 0))
    assert earlier["evidence"][0]["upstream_version"] == "A"


def test_duplicate_after_restart(tmp_path: Path) -> None:
    db = tmp_path / "pet.db"
    store1 = PatientEvidenceStore(db)
    svc1 = PatientEvidenceService(store1)
    pr = MedxPrincipal.demo(tenant_id="t", patient_id="p")
    svc1.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Obs",
        upstream_id="r",
        payload={"x": 1},
        upstream_version=None,
    )
    store1.close()
    store2 = PatientEvidenceStore(db)
    svc2 = PatientEvidenceService(store2)
    again = svc2.intake(
        pr,
        patient_id="p",
        source_namespace="ns",
        resource_type="Obs",
        upstream_id="r",
        payload={"x": 1},
        upstream_version=None,
    )
    assert again.outcome == "duplicate"
