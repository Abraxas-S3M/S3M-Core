"""Care episode isolated synthetic release bootstrap (Prompt 57)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.care_episode_acceptance.bootstrap import bootstrap_isolated_release
from src.medical.care_episode_acceptance.layout import CareEpisodeAcceptanceLayout


@pytest.fixture
def care_layout(tmp_path: Path) -> CareEpisodeAcceptanceLayout:
    return CareEpisodeAcceptanceLayout(hospital=__import__(
        "src.medical.hospital_acceptance.store_layout", fromlist=["HospitalAcceptanceLayout"]
    ).HospitalAcceptanceLayout(tmp_path / "care_episode"))


def test_bootstrap_writes_role_scripts(care_layout: CareEpisodeAcceptanceLayout) -> None:
    manifest = bootstrap_isolated_release(care_layout, run_hospital_api_rehearsal=False)
    assert manifest["synthetic_label"]
    assert care_layout.demo_sqlite.is_file()
    assert care_layout.role_scripts.is_file()
    assert manifest["shift_transfer"]["obligation_id"]
    assert manifest["patient_information_request"]["request_id"]
