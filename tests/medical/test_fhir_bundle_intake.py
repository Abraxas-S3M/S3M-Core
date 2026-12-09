"""FHIR collection Bundle intake — demo06 fixtures and edge cases."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.medical.fhir.intake import import_fhir_bundle_envelope, load_fixture_envelope
from src.medical.fhir.store import MedxIntakeStore
from src.medical.fhir.workflow import DEMO06_FINDING_ID, DEMO06_OBLIGATION_ID
from src.medical.fhir.references import resolve_reference, ReferenceIndex

_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "medical" / "fhir" / "demo06"
_ORIGINAL = _FIXTURE_DIR / "demo06_original.envelope.json"
_AMENDED = _FIXTURE_DIR / "demo06_amended.envelope.json"


@pytest.fixture
def store() -> MedxIntakeStore:
    return MedxIntakeStore(db_path=":memory:")


def test_demo06_original_then_amended_prompt06_outcomes(store: MedxIntakeStore) -> None:
    original = load_fixture_envelope(str(_ORIGINAL))
    amended = load_fixture_envelope(str(_AMENDED))

    r1 = import_fhir_bundle_envelope(original, store=store)
    assert r1.status == "committed"
    assert r1.workflow["finding_status"] == "stable"
    assert r1.workflow["obligation_status"] == "satisfied"

    r2 = import_fhir_bundle_envelope(amended, store=store)
    assert r2.status == "committed"
    assert r2.workflow["finding_status"] == "affected"
    assert r2.workflow["obligation_status"] == "reopened"

    finding = store.get_finding(DEMO06_FINDING_ID)
    obligation = store.get_obligation(DEMO06_OBLIGATION_ID)
    assert finding is not None and finding["status"] == "affected"
    assert obligation is not None and obligation["status"] == "reopened"
    locator = json.loads(finding["evidence_locator_json"])
    assert locator["path"] == "conclusion"
    assert locator["resourceType"] == "DiagnosticReport"


def test_idempotent_retry_after_success(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    first = import_fhir_bundle_envelope(env, store=store)
    second = import_fhir_bundle_envelope(env, store=store)
    assert first.status == "committed"
    assert second.status == "committed"
    assert second.idempotent_replay is True


def test_idempotent_key_conflict(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    import_fhir_bundle_envelope(env, store=store)
    mutated = copy.deepcopy(env)
    mutated["bundle"]["entry"][0]["resource"]["name"][0]["family"] = "Changed"
    conflict = import_fhir_bundle_envelope(mutated, store=store)
    assert conflict.status == "rejected"
    assert "idempotency_key_conflict" in conflict.errors


def test_reordered_entries_same_outcome(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    entries = list(env["bundle"]["entry"])
    reordered = copy.deepcopy(env)
    reordered["import_idempotency_key"] = "demo06-reorder"
    reordered["bundle"]["entry"] = list(reversed(entries))
    result = import_fhir_bundle_envelope(reordered, store=store)
    assert result.status == "committed"
    assert result.workflow["finding_status"] == "stable"


def test_duplicate_fullurl_conflicting_content_rejected(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    dup = copy.deepcopy(env)
    dup["import_idempotency_key"] = "demo06-dup-url"
    entry = copy.deepcopy(dup["bundle"]["entry"][1])
    entry["resource"]["id"] = "obs-conflict"
    dup["bundle"]["entry"].append(entry)
    result = import_fhir_bundle_envelope(dup, store=store)
    assert result.status == "rejected"
    assert any("duplicate_fullurl_conflict" in e for e in result.errors)


def test_patient_mismatch_rejected(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    bad = copy.deepcopy(env)
    bad["import_idempotency_key"] = "demo06-patient-mismatch"
    bad["patient_binding_id"] = "patient-other"
    result = import_fhir_bundle_envelope(bad, store=store)
    assert result.status == "rejected"
    assert "patient_binding_mismatch" in result.errors


def test_missing_result_quarantine_receipt(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    missing = copy.deepcopy(env)
    missing["import_idempotency_key"] = "demo06-missing-result"
    for entry in missing["bundle"]["entry"]:
        res = entry.get("resource") or {}
        if res.get("resourceType") == "DiagnosticReport":
            res["result"] = [{"reference": "Observation/missing-obs"}]
    result = import_fhir_bundle_envelope(missing, store=store)
    assert result.status == "committed"
    assert result.quarantine_receipts


def test_malformed_observation_value_rejected(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    bad = copy.deepcopy(env)
    bad["import_idempotency_key"] = "demo06-bad-qty"
    for entry in bad["bundle"]["entry"]:
        res = entry.get("resource") or {}
        if res.get("resourceType") == "Observation":
            res["valueQuantity"] = {"value": "not-a-number", "unit": "%"}
    result = import_fhir_bundle_envelope(bad, store=store)
    assert result.status == "rejected"
    assert any("malformed_observation" in e for e in result.errors)


def test_unsupported_resource_type_rejected(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    bad = copy.deepcopy(env)
    bad["import_idempotency_key"] = "demo06-encounter"
    bad["bundle"]["entry"].append(
        {
            "resource": {
                "resourceType": "Encounter",
                "id": "enc-1",
                "status": "finished",
                "class": {"code": "AMB"},
                "subject": {"reference": "Patient/patient-demo-06"},
            }
        }
    )
    result = import_fhir_bundle_envelope(bad, store=store)
    assert result.status == "rejected"
    assert any("unsupported_resource_type" in e for e in result.errors)


def test_retry_after_transaction_failure(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    failed = import_fhir_bundle_envelope(env, store=store, simulate_transaction_failure=True)
    assert failed.status == "failed"
    retry = import_fhir_bundle_envelope(env, store=store)
    assert retry.status == "committed"


def test_external_reference_inert(store: MedxIntakeStore) -> None:
    env = load_fixture_envelope(str(_ORIGINAL))
    ext = copy.deepcopy(env)
    ext["import_idempotency_key"] = "demo06-ext-ref"
    for entry in ext["bundle"]["entry"]:
        res = entry.get("resource") or {}
        if res.get("resourceType") == "DiagnosticReport":
            res["result"] = [
                {"reference": "https://example.invalid/fhir/Observation/remote"},
                {"reference": "urn:uuid:11111111-1111-4111-8111-111111111102"},
            ]
    result = import_fhir_bundle_envelope(ext, store=store)
    assert result.status == "committed"


def test_amended_without_predecessor_metadata_still_commits(store: MedxIntakeStore) -> None:
    """Predecessor order is never inferred from amended status alone."""
    import_fhir_bundle_envelope(load_fixture_envelope(str(_ORIGINAL)), store=store)
    amended = load_fixture_envelope(str(_AMENDED))
    del amended["predecessor"]
    amended["import_idempotency_key"] = "demo06-no-predecessor"
    result = import_fhir_bundle_envelope(amended, store=store)
    assert result.status == "committed"
    assert result.workflow.get("amendment_detected") is not True


def test_history_binding_resolves(store: MedxIntakeStore) -> None:
    entries = load_fixture_envelope(str(_AMENDED))["bundle"]["entry"]
    index = ReferenceIndex.build(entries, source_scope_prefix="urn:medx:intake:medplum-staging")
    resolved = resolve_reference("DiagnosticReport/rad-demo-06/_history/2", index)
    assert resolved is not None
    assert resolved.immutable_revision_key == "DiagnosticReport/rad-demo-06/_history/2"


def test_api_demo06_route() -> None:
    from fastapi.testclient import TestClient

    from src.api.server import app

    client = TestClient(app)
    resp = client.post("/api/medx/fhir/intake/demo06")
    assert resp.status_code == 200
    body = resp.json()
    assert body["amended_import"]["workflow"]["finding_status"] == "affected"
    assert body["amended_import"]["workflow"]["obligation_status"] == "reopened"