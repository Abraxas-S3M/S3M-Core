"""Isolated SQLite layout for MEDX pilot rehearsal — no shared hospital stores."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from contextlib import contextmanager
from typing import Dict, Iterator


@dataclass(frozen=True)
class PilotStoreLayout:
    """Per-run synthetic store paths; mission: prevent cross-rehearsal contamination."""

    root: Path

    @property
    def profile_db(self) -> Path:
        return self.root / "profile.db"

    @property
    def fhir_intake_db(self) -> Path:
        return self.root / "fhir_intake.db"

    @property
    def follow_up_db(self) -> Path:
        return self.root / "follow_up.db"

    @property
    def case_db(self) -> Path:
        return self.root / "case.db"

    @property
    def persistence_db(self) -> Path:
        return self.root / "persistence.db"

    @property
    def change_brief_db(self) -> Path:
        return self.root / "change_brief.db"

    @property
    def companion_db(self) -> Path:
        return self.root / "patient_companion.db"

    @property
    def genetics_db(self) -> Path:
        return self.root / "genomic_reinterpretation.db"

    @property
    def research_db(self) -> Path:
        return self.root / "research_sites.db"

    @property
    def checkpoint_file(self) -> Path:
        return self.root / "pilot_checkpoint.json"

    @property
    def scorecard_file(self) -> Path:
        return self.root / "readiness_scorecard.json"

    def ensure_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def as_env(self) -> Dict[str, str]:
        return {
            "S3M_MEDX_API_ENABLED": "true",
            "S3M_MEDX_WORKFLOW_ENABLED": "true",
            "S3M_MEDX_INFERENCE_ENABLED": "false",
            "S3M_MEDX_PILOT_DB_DIR": str(self.root),
            "S3M_MEDX_PROFILE_DB": str(self.profile_db),
            "S3M_MEDX_FHIR_INTAKE_DB": str(self.fhir_intake_db),
            "S3M_MEDX_FOLLOW_UP_DB": str(self.follow_up_db),
            "S3M_MEDX_CASE_DB": str(self.case_db),
            "MEDX_DB_PATH": str(self.persistence_db),
            "MEDX_WORKFLOW_DB_PATH": str(self.change_brief_db),
            "S3M_MEDX_COMPANION_DB": str(self.companion_db),
            "S3M_MEDX_GENETICS_DB": str(self.genetics_db),
            "S3M_MEDX_RESEARCH_DB": str(self.research_db),
        }

    def unlink_all(self) -> None:
        for path in (
            self.profile_db,
            self.fhir_intake_db,
            self.follow_up_db,
            self.case_db,
            self.persistence_db,
            self.change_brief_db,
            self.companion_db,
            self.genetics_db,
            self.research_db,
            self.checkpoint_file,
        ):
            path.unlink(missing_ok=True)
            for suffix in ("-wal", "-shm"):
                Path(f"{path}{suffix}").unlink(missing_ok=True)


def default_layout(run_id: str = "local") -> PilotStoreLayout:
    base = Path(os.environ.get("S3M_MEDX_PILOT_DB_DIR", "") or f"data/medx_pilot_rehearsal/{run_id}")
    return PilotStoreLayout(base.resolve())


def apply_layout(layout: PilotStoreLayout) -> None:
    layout.ensure_dirs()
    for key, value in layout.as_env().items():
        os.environ[key] = value


@dataclass
class _PilotEnvToken:
    layout: PilotStoreLayout
    prior: Dict[str, str | None]


@contextmanager
def pilot_env_context(layout: PilotStoreLayout) -> Iterator[_PilotEnvToken]:
    """Apply isolated env for a rehearsal run; restores prior values on exit."""
    layout.ensure_dirs()
    keys = layout.as_env().keys()
    prior = {k: os.environ.get(k) for k in keys}
    apply_layout(layout)
    token = _PilotEnvToken(layout=layout, prior=prior)
    try:
        yield token
    finally:
        for key, old in prior.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old