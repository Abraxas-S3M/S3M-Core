"""Service-line pilot rehearsal — prompts 51–59 (synthetic only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.service_line_pilot.constants import SCENARIO_CONNECTED, SERVICE_LINE_LABEL
from src.medical.service_line_pilot.release_package import verify_offline_release_package
from src.medical.service_line_pilot.rehearsal import ServiceLinePilotRehearsal
from src.medical.service_line_pilot.store_layout import ServiceLinePilotLayout
from src.medical.synthetic_case.service import get_synthetic_case_service


@pytest.fixture
def service_line_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ServiceLinePilotLayout:
    layout = ServiceLinePilotLayout(tmp_path / "service_line")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_HOSPITAL_ACCEPTANCE_DIR", str(layout.root))
    from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout

    pilot = PilotStoreLayout(layout.as_pilot_root())
    pilot.ensure_dirs()
    apply_layout(pilot)
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    yield layout


def test_offline_release_manifest_verifies() -> None:
    result = verify_offline_release_package()
    assert result["ok"] is True
    assert len(result["site_profiles"]) == 2


def test_service_line_connected_rehearsal(service_line_layout: ServiceLinePilotLayout) -> None:
    rehearsal = ServiceLinePilotRehearsal(service_line_layout)
    result = rehearsal.run(scenario=SCENARIO_CONNECTED, patient_locale="ar", write_record=True)
    assert result["synthetic_label"] == SERVICE_LINE_LABEL
    assert result["summary"]["checks_failed"] == 0
    assert result["connected_workflow"]["obligation_reopened"] is True
    assert result["connected_workflow"]["patient_locale"] == "ar"
    assert service_line_layout.release_record.is_file()
    record = json.loads(service_line_layout.release_record.read_text(encoding="utf-8"))
    assert record["release_classification"] == "synthetic_service_line_pilot_rehearsal"
    assert record["engineering_outcomes_only"] is True
    assert record["git"]["medx_scope_diff"]["ok"] is True or not record["git"]["medx_scope_diff"]["changed_files"]


def test_hospital_acceptance_legacy_subcommand_unchanged() -> None:
    from scripts.medical import medx_pilot_rehearsal

    assert callable(medx_pilot_rehearsal.cmd_hospital_acceptance)
    assert callable(medx_pilot_rehearsal.cmd_run)