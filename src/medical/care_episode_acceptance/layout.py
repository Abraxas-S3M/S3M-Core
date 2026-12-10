"""Isolated store layout for Prompt 57 care episode browser acceptance."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout


@dataclass(frozen=True)
class CareEpisodeAcceptanceLayout:
    """Nested under hospital acceptance so site policies and demo06 PET paths stay aligned."""

    hospital: HospitalAcceptanceLayout

    @property
    def root(self) -> Path:
        return self.hospital.root

    @property
    def demo_sqlite(self) -> Path:
        return self.hospital.as_pilot_root() / "demo.sqlite3"

    @property
    def follow_up_db(self) -> Path:
        return self.root / "care_episode_follow_up.db"

    @property
    def acceptance_report(self) -> Path:
        return self.root / "care_episode_browser_acceptance_report.json"

    @property
    def role_scripts(self) -> Path:
        return self.root / "role_scripts.json"


def default_care_episode_layout(run_id: str = "care-episode-acceptance") -> CareEpisodeAcceptanceLayout:
    base = Path(
        os.environ.get("S3M_MEDX_CARE_EPISODE_ACCEPTANCE_DIR", "")
        or f"data/medx_care_episode_acceptance/{run_id}"
    )
    hospital = HospitalAcceptanceLayout(base.resolve())
    return CareEpisodeAcceptanceLayout(hospital=hospital)