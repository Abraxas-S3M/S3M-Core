"""MEDX genomic evidence foundation — synthetic germline fixtures only."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api import medical_workflow_routes
from src.api.server import app
from src.medical.genomic.authz import GENOMIC_REVIEW_PURPOSE
from src.medical.genomic.intake import load_fixture_file, parse_fixture_document
from src.medical.genomic.matching import build_match_key, keys_are_same
from src.medical.genomic.models import AssertionLayer
from src.medical.genomic.service import GenomicEvidenceService, get_genomic_evidence_service
from src.medical.genomic.store import GenomicEvidenceStore, migrate_genomic_schema
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_principal, override_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE_DIR = _REPO / "fixtures" / "medical" / "genomic"
_PATIENT = "synthetic-patient-genomic-alpha"

client = TestClient(app)


def _genomic_principal(
    *,
    actor_id: str = "genomic-reviewer",
    sources: tuple[str, ...] = ("synthetic_genomics_lab_a", "synthetic_genomics_lab_b"),
    import_ok: bool = True,
) -> MedxWorkflowPrincipal:
    caps = [MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.GENOMIC_REVIEW]
    if import_ok:
        caps.append(MedxCapability.IMPORT)
    return MedxWorkflowPrincipal(
        actor_id=actor_id,
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset(caps),
        patient_grants=frozenset(["synthetic-patient-genomic-*"]),
        source_grants=frozenset(sources),
        auth_source="test",
    )


@pytest.fixture()
def genomic_stack(tmp_path, monkeypatch):
    db_path = tmp_path / "genomic.sqlite3"
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    migrate_genomic_schema(conn)
    store = GenomicEvidenceStore(conn=conn)
    service = GenomicEvidenceService(store=store)
    principal = _genomic_principal()
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    get_genomic_evidence_service.cache_clear()
    monkeypatch.setattr(
        "src.medical.genomic.service.get_genomic_evidence_service", lambda: service
    )
    monkeypatch.setattr(medical_workflow_routes, "get_genomic_evidence_service", lambda: service)
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(principal)
    yield service, principal, store
    app.dependency_overrides.pop(get_medx_workflow_principal, None)
    get_genomic_evidence_service.cache_clear()
    conn.close()


def test_fixture_format_and_match_key_deterministic() -> None:
    doc = json.loads((_FIXTURE_DIR / "01_initial_report_v1.json").read_text(encoding="utf-8"))
    payload = parse_fixture_document(doc)
    key_a = build_match_key(payload.variant)
    key_b = build_match_key(payload.variant)
    assert key_a.confident and key_b.key
    assert keys_are_same(key_a.key, key_b.key)


def test_duplicate_delivery(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    path = _FIXTURE_DIR / "01_initial_report_v1.json"
    first = service.intake_fixture_path(principal, str(path))
    second = service.intake_fixture_path(principal, str(path))
    assert first["outcome"] == "accepted"
    assert second["outcome"] == "duplicate"
    assert second["revision_id"] == first["revision_id"]


def test_conflicting_classifications_separate_assertions(genomic_stack) -> None:
    service, principal, store = genomic_stack
    path = _FIXTURE_DIR / "01_initial_report_v1.json"
    accepted = service.intake_fixture_path(principal, str(path))
    rev = accepted["revision_id"]
    aid = store.record_conflicting_classification_delivery(
        base_revision_id=rev,
        classification="vus",
        summary="Director dissent recorded as second source assertion.",
        learned_at="2024-06-01T09:00:00+00:00",
    )
    card = service.report_card(principal, revision_id=rev)
    layers = {a["layer"] for a in card["source_assertions"]}
    assert AssertionLayer.LAB_INTERPRETATION.value in layers
    classes = sorted(a["classification"] for a in card["source_assertions"])
    assert classes == ["likely_pathogenic", "vus"]
    assert aid


def test_corrected_report_supersedes_without_erasing_prior_review(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    v1 = service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    service.record_clinician_review(
        principal, revision_id=v1["revision_id"], summary="Reviewed v1 likely pathogenic wording."
    )
    v2 = service.intake_fixture_path(principal, str(_FIXTURE_DIR / "02_corrected_report_v2.json"))
    assert v2["outcome"] == "accepted"
    old_card = service.report_card(principal, revision_id=v1["revision_id"])
    assert len(old_card["clinician_reviews"]) == 1
    new_card = service.report_card(principal, revision_id=v2["revision_id"])
    assert new_card["lab_interpretation"]["classification"] == "pathogenic"
    assert old_card["lab_interpretation"]["classification"] == "likely_pathogenic"


def test_missing_reference_context_unresolved(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    result = service.intake_fixture_path(principal, str(_FIXTURE_DIR / "03_missing_reference_context.json"))
    assert result["unresolved_entry_id"]
    audit = service.audit_summary(principal, _PATIENT)
    assert audit["unresolved_variant_count"] >= 1
    assert "reference_assembly" in audit["unresolved"][0]["missing_fields"]


def test_different_namespaces_not_merged(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "04_lab_b_second_namespace.json"))
    audit = service.audit_summary(principal, _PATIENT)
    assert audit["report_count"] == 2
    export = service.export_bundle(principal, _PATIENT)
    classifications = [
        r["lab_interpretation"]["classification"] for r in export["reports"]
    ]
    assert "likely_pathogenic" in classifications
    assert "benign" in classifications


def test_wrong_patient_binding_rejected(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    doc = json.loads((_FIXTURE_DIR / "01_initial_report_v1.json").read_text(encoding="utf-8"))
    doc["patient_id"] = "synthetic-patient-other-tenant"
    with pytest.raises(Exception):
        service.intake_fixture_document(principal, doc)
    resp = client.post(
        f"/api/medx/workflow/patients/{_PATIENT}/genomic/intake",
        json={"fixture": doc, "purpose": GENOMIC_REVIEW_PURPOSE},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "wrong_patient_binding"


def test_late_arrival_and_historical_replay(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "05_late_arrival_backdated.json"))
    at_review = service.timeline(principal, _PATIENT, learned_before="2024-05-25T00:00:00+00:00")
    assert len(at_review) == 1
    full = service.timeline(principal, _PATIENT)
    assert len(full) == 2


def test_revoked_genomic_source_hides_lab_b(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "04_lab_b_second_namespace.json"))
    revoked = _genomic_principal(sources=("synthetic_genomics_lab_a",))
    timeline = service.timeline(revoked, _PATIENT)
    assert len(timeline) == 1
    assert timeline[0]["source_id"] == "synthetic_genomics_lab_a"


def test_authorized_report_card_shows_unreported_fields_explicitly(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    result = service.intake_fixture_path(principal, str(_FIXTURE_DIR / "03_missing_reference_context.json"))
    card = service.report_card(principal, revision_id=result["revision_id"])
    assert card["fields"]["reference_assembly"] == "unreported"
    assert card["fields"]["transcript_id"] == "unreported"


def test_historical_snapshot_excludes_post_review_learned_assertions(genomic_stack) -> None:
    service, principal, store = genomic_stack
    v1 = service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    store.record_conflicting_classification_delivery(
        base_revision_id=v1["revision_id"],
        classification="vus",
        summary="Late dissent.",
        learned_at="2024-06-10T12:00:00+00:00",
    )
    card_now = service.report_card(principal, revision_id=v1["revision_id"])
    card_then = service.report_card(
        principal,
        revision_id=v1["revision_id"],
        as_of_learned_at="2024-06-05T00:00:00+00:00",
    )
    assert len(card_now["source_assertions"]) == 2
    assert len(card_then["source_assertions"]) == 1


def test_api_routes_measured(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    service.seed_catalog(principal)
    timeline = client.get(
        f"/api/medx/workflow/patients/{_PATIENT}/genomic/timeline",
        params={"purpose": GENOMIC_REVIEW_PURPOSE},
    )
    assert timeline.status_code == 200
    entries = timeline.json()["entries"]
    assert len(entries) >= 4
    rev = entries[0]["revision_id"]
    card = client.get(
        f"/api/medx/workflow/patients/{_PATIENT}/genomic/reports/{rev}",
    )
    assert card.status_code == 200
    body = card.json()
    assert body["card_type"] == "source_linked_germline_report"
    audit = client.get(f"/api/medx/workflow/patients/{_PATIENT}/genomic/audit-summary")
    assert audit.status_code == 200
    assert audit.json()["report_count"] == len(entries)


def test_conflicting_upstream_version_intake(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    doc = json.loads((_FIXTURE_DIR / "01_initial_report_v1.json").read_text(encoding="utf-8"))
    doc["lab_interpretation"]["classification"] = "pathogenic"
    doc["delivery_id"] = "del-genomic-conflict"
    outcome = service.intake_fixture_document(principal, doc)
    assert outcome["outcome"] == "conflicting"


def test_citation_edges_resolve(genomic_stack) -> None:
    service, principal, _ = genomic_stack
    v1 = service.intake_fixture_path(principal, str(_FIXTURE_DIR / "01_initial_report_v1.json"))
    edges = service.citation_edges(principal, v1["revision_id"])
    assert edges
    card = service.report_card(principal, revision_id=v1["revision_id"])
    assert card["lab_interpretation"]["resolved_citations"][0]["valid"] is True


def test_load_fixture_file_roundtrip() -> None:
    payload = load_fixture_file(_FIXTURE_DIR / "01_initial_report_v1.json")
    assert payload.fhir_binding is not None
    assert payload.variant.reported_variant_id == "SYN-BRCA1-9999X"
