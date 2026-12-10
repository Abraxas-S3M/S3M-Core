"""Store layout for hospital acceptance — separate from legacy pilot run-id paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class HospitalAcceptanceLayout:
    """Isolated stores for integration rehearsal; avoids contaminating pilot demos 21–29."""

    root: Path

    @property
    def acceptance_record(self) -> Path:
        return self.root / "hospital_acceptance_record.json"

    @property
    def handoff_db(self) -> Path:
        return self.root / "clinical_handoff.db"

    @property
    def bindings_db(self) -> Path:
        return self.root / "site_bindings.db"

    @property
    def silent_pilot_artifact(self) -> Path:
        return self.root / "silent_pilot_results.json"

    def as_pilot_root(self) -> Path:
        """Nested under acceptance root so pilot store env vars stay isolated."""
        return self.root / "pet_workflow_stores"


def default_hospital_layout(run_id: str = "hospital-acceptance") -> HospitalAcceptanceLayout:
    base = Path(
        os.environ.get("S3M_MEDX_HOSPITAL_ACCEPTANCE_DIR", "")
        or f"data/medx_hospital_acceptance/{run_id}"
    )
    return HospitalAcceptanceLayout(base.resolve())