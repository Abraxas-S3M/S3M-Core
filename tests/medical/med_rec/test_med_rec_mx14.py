"""MX-14 medication and supplement reconciliation acceptance tests."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_med_rec_routes import router
from src.medical.med_rec.discrepancies import detect_discrepancies
from src.medical.med_rec.merge import merge_source_lines
from src.medical.med_rec.models import IngestSourcesRequest, ReconcileActionRequest
from src.medical.med_rec.constants import SOURCE_EHR_REQUEST
from src.medical.patient_inputs.models import EntryProvenance, PatientInputRecord, ProvenanceSource, SupplementScanRequest
from src.medical.patient_inputs import supplements as supplements_mod
from src.medical.patient_inputs.store import PatientInputsStore
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from tests.medical.med_rec.conftest import load_mx14_fixture, make_clinician

_PATIENT_ID = "syn-patient-mx14"


def _provenance() -> EntryProvenance:
    now = datetime.now(timezone.utc)
    return EntryProvenance(
        source=ProvenanceSource.PATIENT,
        measured_at=now,
        entered_at=now,
        verified=False,
    )


def test_duplicate_across_sources_merged(med_rec_env) -> None:
    fixture = load_mx14_fixture()
    principal = make_clinician()
    req = IngestSourcesRequest(
        patient_id=_PATIENT_ID,
        ehr_medications=fixture["ehr_medications"],
        pharmacy_dispenses=fixture["pharmacy_dispenses"],
        include_patient_supplements=False,
    )
    view = med_rec_env.ingest_sources(principal=principal, patient_id=_PATIENT_ID, req=req)
    metformin_props = [p for p in view.proposed_medications if (p.get("rxcui") or "") == "860975"]
    assert len(metformin_props) == 1
    assert len(view.merge_events) >= 1
    assert view.canonical_medications == []


def test_supplement_mapped_to_ingredients(med_rec_env) -> None:
    principal = make_clinician()
    store = PatientInputsStore(":memory:")
    body = supplements_mod.build_supplement_entry(
        SupplementScanRequest(
            patient_id=_PATIENT_ID,
            dsld_product_id="dsld-syn-1001",
            provenance=_provenance(),
        )
    )
    store.save_entry(
        PatientInputRecord(
            entry_id=body["entry_id"],
            tenant_id=principal.tenant_id or "synthetic-tenant-a",
            patient_id=_PATIENT_ID,
            input_type="supplement",
            provenance=_provenance(),
            body=body,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
    )
    from src.medical.med_rec import patient_inputs_port as pip

    pip.set_patient_supplement_port_for_tests(pip.DefaultPatientSupplementPort(store=store))
    req = IngestSourcesRequest(
        patient_id=_PATIENT_ID,
        ehr_medications=[],
        pharmacy_dispenses=[],
        include_patient_supplements=True,
    )
    view = med_rec_env.ingest_sources(principal=principal, patient_id=_PATIENT_ID, req=req)
    supp = next(p for p in view.proposed_medications if p.get("is_supplement"))
    assert supp["ingredients"][0]["name"] == "Cholecalciferol"


def test_discrepancy_list_for_synthetic_patient(med_rec_env) -> None:
    fixture = load_mx14_fixture()
    principal = make_clinician()
    req = IngestSourcesRequest(
        patient_id=_PATIENT_ID,
        ehr_medications=fixture["ehr_medications"],
        pharmacy_dispenses=fixture["pharmacy_dispenses"],
        include_patient_supplements=False,
    )
    view = med_rec_env.ingest_sources(principal=principal, patient_id=_PATIENT_ID, req=req)
    kinds = {d["kind"] for d in view.discrepancies}
    assert "missing_ehr_order" in kinds


def test_no_automatic_canonical_without_clinician_action(med_rec_env) -> None:
    fixture = load_mx14_fixture()
    principal = make_clinician()
    req = IngestSourcesRequest(
        patient_id=_PATIENT_ID,
        ehr_medications=fixture["ehr_medications"],
        pharmacy_dispenses=[],
        include_patient_supplements=False,
    )
    ingested = med_rec_env.ingest_sources(principal=principal, patient_id=_PATIENT_ID, req=req)
    assert ingested.canonical_medications == []
    proposal_id = ingested.proposed_medications[0]["proposal_id"]
    after = med_rec_env.reconcile(
        principal=principal,
        patient_id=_PATIENT_ID,
        req=ReconcileActionRequest(
            patient_id=_PATIENT_ID,
            action="accept_proposal",
            proposal_id=proposal_id,
        ),
    )
    assert len(after.canonical_medications) == 1
    assert after.treatment_route_score_feed["requires_clinician_approval"] is False


def test_discontinued_but_taking_detected() -> None:
    from src.medical.med_rec.constants import SOURCE_PHARMACY_DISPENSE

    lines = [
        {
            "line_id": "ehr-1",
            "source": SOURCE_EHR_REQUEST,
            "status": "stopped",
            "rxcui": "12345",
            "display_name": "Synthetic aspirin concept",
            "dose_text": "81 mg daily",
        },
        {
            "line_id": "pharm-1",
            "source": SOURCE_PHARMACY_DISPENSE,
            "status": "completed",
            "rxcui": "12345",
            "display_name": "Synthetic aspirin concept",
            "dose_text": "81 mg daily",
        },
    ]
    merged, _ = merge_source_lines(lines)
    discs = detect_discrepancies(merged_proposals=merged, raw_source_lines=lines)
    assert any(d["kind"] == "discontinued_but_taking" for d in discs)


def test_reconcile_route_smoke(med_rec_env) -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_medx_workflow_fixture_principal] = make_clinician
    client = TestClient(app)
    fixture = load_mx14_fixture()
    resp = client.post(
        f"/api/medical/med_rec/patients/{_PATIENT_ID}/sources/ingest",
        json={
            "patient_id": _PATIENT_ID,
            "ehr_medications": fixture["ehr_medications"],
            "pharmacy_dispenses": [],
            "include_patient_supplements": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["draft_notice"] == "DRAFT — clinician review required"
