"""Slow Medplum + Synthea Patient 360 rehearsal — live stack optional."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from urllib.request import urlopen

import pytest

from src.medical.config import clear_fhir_backend_config_cache
from src.medical.fhir.medplum_staging_backend import MedplumStagingFhirBackend
from src.medical.inference_providers.transport import RecordedExchange, RecordedTransport
from src.medical.patient360 import build_patient_360

_REPO = Path(__file__).resolve().parents[2]
_FIX = _REPO / "fixtures" / "medical" / "fhir" / "medplum_staging"


def _medplum_stack_available(base_url: str) -> bool:
    try:
        host = base_url.split("://", 1)[-1].split("/", 1)[0]
        hostname = host.split(":")[0]
        port = int(host.split(":")[1]) if ":" in host else 8103
        with socket.create_connection((hostname, port), timeout=2):
            pass
        with urlopen(f"{base_url.rstrip('/')}/healthcheck", timeout=5) as resp:  # noqa: S310
            payload = json.loads(resp.read().decode("utf-8"))
            return bool(payload)
    except Exception:
        return False


@pytest.mark.slow
def test_patient_360_renders_synthea_patient_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end Patient 360 assembly using recorded Medplum $everything (no Docker required)."""
    token = json.loads((_FIX / "oauth_token.json").read_text(encoding="utf-8"))
    everything = json.loads((_FIX / "synthea_mx24_0042_everything.json").read_text(encoding="utf-8"))
    pair = [
        RecordedExchange(method="POST", url_suffix="/oauth2/token", status=200, response=token),
        RecordedExchange(method="GET", url_suffix="/$everything", status=200, response=everything),
    ]
    transport = RecordedTransport(pair + pair)
    monkeypatch.setenv("S3M_MEDX_FHIR_BACKEND", "medplum_staging")
    monkeypatch.setenv("S3M_MEDX_MEDPLUM_BASE_URL", "http://recorded-medplum.test")
    monkeypatch.setenv("S3M_MEDX_MEDPLUM_CLIENT_ID", "synthetic-client")
    monkeypatch.setenv("S3M_MEDX_MEDPLUM_CLIENT_SECRET", "synthetic-secret")
    clear_fhir_backend_config_cache()
    backend = MedplumStagingFhirBackend(transport=transport)
    monkeypatch.setattr("src.medical.patient360.get_primary_fhir_backend", lambda: backend)
    dash = build_patient_360(seed=42)
    assert "SYNTHETIC" in dash["synthetic_label"]
    assert len(dash["laboratory_results"]) >= 2
    assert dash["fhir_backend"]["runtime_backend"] == "medplum_staging"
    assert dash["clinical_evidence"]["human_review_required"] is True


@pytest.mark.slow
def test_patient_360_live_medplum_stack_if_available(monkeypatch: pytest.MonkeyPatch) -> None:
    base = (os.environ.get("S3M_MEDX_MEDPLUM_BASE_URL") or "http://127.0.0.1:8103").strip()
    if not _medplum_stack_available(base):
        pytest.skip("Medplum staging stack not reachable (operator/docker-compose.medx-staging.yml)")
    client_id = (os.environ.get("S3M_MEDX_MEDPLUM_CLIENT_ID") or "").strip()
    client_secret = (os.environ.get("S3M_MEDX_MEDPLUM_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        pytest.skip("Medplum OAuth env not configured for live E2E")
    monkeypatch.setenv("S3M_MEDX_FHIR_BACKEND", "medplum_staging")
    clear_fhir_backend_config_cache()
    dash = build_patient_360(seed=42)
    assert dash["laboratory_results"]
    assert dash["fhir_backend"]["primary"]["backend_id"] in ("medplum", "medplum_staging")
