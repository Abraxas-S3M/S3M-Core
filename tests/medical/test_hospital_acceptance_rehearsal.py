"""Hospital acceptance rehearsal — prompts 41–50 (synthetic integration only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.medical.hospital_acceptance.constants import HOSPITAL_ACCEPTANCE_LABEL
from src.medical.hospital_acceptance.rehearsal import HospitalAcceptanceRehearsal
from src.medical.hospital_acceptance.site_contract import load_site_contract, verify_site_conformance
from src.medical.hospital_acceptance.constants import SITE_ALPHA_CONTRACT, SITE_BETA_CONTRACT
from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout
from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.service import get_synthetic_case_service


@pytest.fixture
def acceptance_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HospitalAcceptanceLayout:
    layout = HospitalAcceptanceLayout(tmp_path / "hospital_acceptance")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_HOSPITAL_ACCEPTANCE_DIR", str(layout.root))
    from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout

    apply_layout(PilotStoreLayout(layout.as_pilot_root()))
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    yield layout


def test_site_contracts_conform() -> None:
    alpha = load_site_contract(SITE_ALPHA_CONTRACT)
    beta = load_site_contract(SITE_BETA_CONTRACT)
    assert verify_site_conformance(alpha)["conformant"] is True
    assert verify_site_conformance(beta)["conformant"] is True
    assert alpha.upstream_patient_id == beta.upstream_patient_id


@pytest.mark.slow
def test_hospital_acceptance_full_rehearsal(acceptance_layout: HospitalAcceptanceLayout) -> None:
    rehearsal = HospitalAcceptanceRehearsal(acceptance_layout)
    result = rehearsal.run(write_record=True, run_pytest=False)
    assert result["synthetic_label"] == HOSPITAL_ACCEPTANCE_LABEL
    assert result["summary"]["checks_failed"] == 0
    assert result["pet_workflow"]["obligation_reopened"] is True
    assert result["handoff"]["retry"]["idempotent_replay"] is True
    assert result["silent_pilot"]["independent_adjudication"]["verdict"] == "agree"
    assert acceptance_layout.acceptance_record.is_file()
    record = json.loads(acceptance_layout.acceptance_record.read_text(encoding="utf-8"))
    assert record["release_classification"] == "synthetic_integration_rehearsal"
    assert record["git"]["medx_scope_diff"]["ok"] is True or not record["git"]["medx_scope_diff"]["changed_files"]


def test_pilot_cli_retains_legacy_run_subcommand() -> None:
    from scripts.medical import medx_pilot_rehearsal

    assert callable(medx_pilot_rehearsal.cmd_run)
    assert callable(medx_pilot_rehearsal.cmd_hospital_acceptance)
