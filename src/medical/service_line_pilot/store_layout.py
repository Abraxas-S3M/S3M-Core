"""Artifact paths for service-line pilot — extends hospital acceptance layout."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout, default_hospital_layout


@dataclass(frozen=True)
class ServiceLinePilotLayout(HospitalAcceptanceLayout):
    """Adds service-line release record, scorecard, and browser capture paths."""

    @property
    def release_record(self) -> Path:
        return self.root / "service_line_release_record.json"

    @property
    def operational_scorecard(self) -> Path:
        return self.root / "operational_scorecard.json"

    @property
    def browser_acceptance(self) -> Path:
        return self.root / "browser_acceptance_results.json"

    @property
    def package_verification(self) -> Path:
        return self.root / "package_verification.json"


def default_service_line_layout(run_id: str = "hospital-acceptance") -> ServiceLinePilotLayout:
    parent = default_hospital_layout(run_id)
    return ServiceLinePilotLayout(parent.root)