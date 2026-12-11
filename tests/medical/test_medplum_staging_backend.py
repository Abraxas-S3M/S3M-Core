"""Medplum staging FHIR adapter tests — recorded HTTP only (no live network in default tests)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.medical.config import clear_fhir_backend_config_cache
from src.medical.fhir.medplum_client import MedplumFhirClient, resolve_medplum_staging_settings
from src.medical.fhir.medplum_staging_backend import MedplumStagingFhirBackend, resolve_runtime_backend_id, synthea_patient_id_for_seed
from src.medical.fhir.synthea_cohort import SyntheaCohortSpec, write_cohort_artifacts
from src.medical.fhir.validate import validate_bundle_minimum
from src.medical.inference_providers.transport import RecordedExchange, RecordedTransport

_REPO = Path(__file__).resolve().parents[2]
_FIX = _REPO / "fixtures" / "medical" / "fhir" / "medplum_staging"


def _recorded_transport() -> RecordedTransport:
    token = json.loads((_FIX / "oauth_token.json").read_text(encoding="utf-8"))
    everything = json.loads((_FIX / "synthea_mx24_0042_everything.json").read_text(encoding="utf-8"))
    return RecordedTransport(
        [
            RecordedExchange(method="POST", url_suffix="/oauth2/token", status=200, response=token),
            RecordedExchange(method="GET", url_suffix="/$everything", status=200, response=everything),
        ]
    )


def test_runtime_backend_defaults_to_fixtures() -> None:
    clear_fhir_backend_config_cache()
    assert resolve_runtime_backend_id() == "fixtures"


def test_synthea_patient_id_maps_seed_to_cohort_slot() -> None:
    assert synthea_patient_id_for_seed(42) == "synthea-mx24-0042"
    assert synthea_patient_id_for_seed(242) == "synthea-mx24-0042"


@pytest.fixture
def medplum_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_MEDPLUM_BASE_URL", "http://recorded-medplum.test")
    monkeypatch.setenv("S3M_MEDX_MEDPLUM_CLIENT_ID", "synthetic-client")
    monkeypatch.setenv("S3M_MEDX_MEDPLUM_CLIENT_SECRET", "synthetic-secret")
    clear_fhir_backend_config_cache()


def test_medplum_client_reads_patient_everything_recorded(medplum_env: None) -> None:
    settings = resolve_medplum_staging_settings()
    client = MedplumFhirClient.from_settings(settings, transport=_recorded_transport())
    bundle = client.read_patient_everything("synthea-mx24-0042")
    assert bundle["resourceType"] == "Bundle"
    assert len(bundle.get("entry") or []) >= 1


def test_medplum_staging_backend_builds_patient_360_bundle(medplum_env: None) -> None:
    settings = resolve_medplum_staging_settings()
    client = MedplumFhirClient.from_settings(settings, transport=_recorded_transport())
    backend = MedplumStagingFhirBackend(client=client)
    assert backend.descriptor().backend_id == "medplum_staging"
    assert backend.descriptor().live_connection is True
    synthetic = backend.read_synthetic_bundle(seed=42)
    assert synthetic.patient_id == "synthea-mx24-0042"
    assert validate_bundle_minimum(synthetic.bundle) == []


def test_synthea_cohort_generation_is_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_FHIR_BACKEND", "fixtures")
    clear_fhir_backend_config_cache()
    spec = SyntheaCohortSpec.from_config()
    spec = SyntheaCohortSpec(
        seed=spec.seed,
        population=5,
        patient_id_prefix=spec.patient_id_prefix,
        output_dir=tmp_path / "cohort",
    )
    first = write_cohort_artifacts(spec)
    second = write_cohort_artifacts(spec)
    assert first["patients"][0]["patient_id"] == second["patients"][0]["patient_id"]
    assert (tmp_path / "cohort" / "manifest.json").is_file()


def test_synthea_load_idempotent_recorded(medplum_env: None) -> None:
    from src.medical.fhir.synthea_cohort import patient_bundle

    spec = SyntheaCohortSpec.from_config()
    spec = SyntheaCohortSpec(seed=spec.seed, population=1, patient_id_prefix=spec.patient_id_prefix, output_dir=spec.output_dir)
    bundle = patient_bundle(spec, 0)
    patient = bundle["entry"][0]["resource"]
    transport = RecordedTransport(
        [
            RecordedExchange(method="POST", url_suffix="/oauth2/token", status=200, response={"access_token": "t"}),
            RecordedExchange(method="POST", url_suffix="/Patient", status=201, response={"resourceType": "Patient", "id": patient["id"]}),
            RecordedExchange(method="POST", url_suffix="/Patient", status=412, response={"resourceType": "OperationOutcome", "issue": []}),
        ]
    )
    settings = resolve_medplum_staging_settings()
    client = MedplumFhirClient.from_settings(settings, transport=transport)
    client.authenticate()
    search = f"identifier={patient['identifier'][0]['system']}|{patient['identifier'][0]['value']}"
    assert client.conditional_create(patient, search=search).status == 201
    assert client.conditional_create(patient, search=search).status == 412
