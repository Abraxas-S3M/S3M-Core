"""Evidence Twin read port for Da Vinci DTR questionnaire population (synthetic PET only)."""

from __future__ import annotations

from typing import Any, Dict, List, Protocol, Set

from src.medical.evidence_twin.fixtures import (
    CASE_VERIFIED,
    FEED_LAB_A,
    FEED_LAB_B,
    INTERNAL_PATIENT_VERIFIED,
    TENANT_ALPHA,
)
from src.medical.evidence_twin.service import PatientEvidenceTwinService, get_pet_service


class EvidenceTwinReader(Protocol):
    def evidence_rows_for_dtr(
        self,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: Set[str],
    ) -> List[Dict[str, Any]]: ...


class PetEvidenceTwinReader:
    """Pull reconciled observation rows and citation refs from the Patient Evidence Twin."""

    def __init__(self, pet: PatientEvidenceTwinService | None = None) -> None:
        self._pet = pet or get_pet_service()

    def evidence_rows_for_dtr(
        self,
        *,
        tenant_id: str,
        internal_patient_id: str,
        granted_feed_ids: Set[str],
    ) -> List[Dict[str, Any]]:
        timeline = self._pet.evidence_timeline(
            tenant_id=tenant_id,
            internal_patient_id=internal_patient_id,
            granted_feed_ids=granted_feed_ids,
        )
        rows: List[Dict[str, Any]] = []
        for entry in timeline:
            refs = _citation_refs_for_entry(entry)
            rows.append(
                {
                    "scoped_key": entry.get("scoped_key"),
                    "label": entry.get("label"),
                    "reconciliation_status": entry.get("reconciliation_status"),
                    "citation_refs": refs,
                    "source_feed_ids": [lineage.get("feed_id") for lineage in entry.get("lineage", [])],
                }
            )
        return rows


def default_synthetic_pet_context() -> tuple[str, str, Set[str]]:
    """Deterministic synthetic patient context for payer demos and tests."""
    pet = get_pet_service()
    pet.reset()
    pet.deliver_deterministic_case(CASE_VERIFIED, feed_b_first=False)
    return TENANT_ALPHA, INTERNAL_PATIENT_VERIFIED, {FEED_LAB_A, FEED_LAB_B}


def _citation_refs_for_entry(entry: Dict[str, Any]) -> List[str]:
    """Map PET timeline entries to knowledge-style citation tokens used in DTR answers."""
    scoped = str(entry.get("scoped_key") or "observation")
    # Stable synthetic ref — ties DTR answers to Evidence Twin scoped keys (not live PMIDs).
    return [f"PET:{scoped}"]
