"""MX-21 personal-fit hook — read-only phenotype port (interface until MX-21 lands)."""

from __future__ import annotations

from typing import Dict, Protocol

from src.medical.pgx.merge import phenotypes_for_interactions
from src.medical.pgx.service import PgxService


class PersonalFitPgxPort(Protocol):
    def phenotypes_for_patient(self, patient_ref: str) -> Dict[str, str]:
        ...


class DefaultPersonalFitPgxPort:
    """Synthetic adapter: exposes resolved PGx phenotypes for personal-fit scoring."""

    def __init__(self, service: PgxService | None = None) -> None:
        self._service = service or PgxService()

    def phenotypes_for_patient(self, patient_ref: str) -> Dict[str, str]:
        profile = self._service.get_profile(patient_ref)
        return phenotypes_for_interactions(profile.phenotypes)
