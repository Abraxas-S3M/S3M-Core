"""High-level Patient Evidence Twin operations with principal enforcement."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from src.medical.pet.errors import MedxPetForbiddenError, MedxPetNotFoundError
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.store import ClinicalTime, IntakeResult, PatientEvidenceStore


def resolve_profile_db_path() -> Path:
    override = (os.environ.get("S3M_MEDX_PROFILE_DB") or "").strip()
    if override:
        return Path(override)
    return Path("data/medx_patient_profile.db")


class PatientEvidenceService:
    def __init__(self, store: PatientEvidenceStore) -> None:
        self._store = store

    def intake(
        self,
        principal: MedxPrincipal,
        *,
        patient_id: str,
        source_namespace: str,
        resource_type: str,
        upstream_id: str,
        payload: Any,
        upstream_version: Optional[str] = None,
        clinical_time: Optional[ClinicalTime] = None,
        predecessor_upstream_version: Optional[str] = None,
        amended: bool = False,
    ) -> IntakeResult:
        principal.require_patient(patient_id)
        return self._store.intake_revision(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            source_namespace=source_namespace,
            resource_type=resource_type,
            upstream_id=upstream_id,
            payload=payload,
            upstream_version=upstream_version,
            clinical_time=clinical_time,
            predecessor_upstream_version=predecessor_upstream_version,
            amended=amended,
        )

    def current_evidence(
        self, principal: MedxPrincipal, *, patient_id: str, as_of_commit: Optional[int] = None
    ) -> list[dict[str, Any]]:
        principal.require_patient(patient_id)
        return self._store.current_evidence_for_patient(
            tenant_id=principal.tenant_id, patient_id=patient_id, as_of_commit=as_of_commit
        )

    def source_history(
        self,
        principal: MedxPrincipal,
        *,
        patient_id: str,
        source_namespace: str,
        resource_type: str,
        upstream_id: str,
    ) -> dict[str, Any]:
        principal.require_patient(patient_id)
        row = self._store.connection.execute(
            """
            SELECT binding_id FROM source_bindings
            WHERE tenant_id=? AND patient_id=? AND source_namespace=? AND resource_type=? AND upstream_id=?;
            """,
            (
                principal.tenant_id,
                patient_id,
                source_namespace,
                resource_type,
                upstream_id,
            ),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError("source binding not found")
        binding_id = int(row["binding_id"])
        revisions = self._store.list_binding_revisions(
            tenant_id=principal.tenant_id, binding_id=binding_id
        )
        head = self._store.get_current_head(tenant_id=principal.tenant_id, binding_id=binding_id)
        return {"binding_id": binding_id, "head_revision": head, "revisions": revisions}

    def checkpoint(self, principal: MedxPrincipal, *, patient_id: str, commit_seq: int) -> dict[str, Any]:
        principal.require_patient(patient_id)
        evidence = self.current_evidence(principal, patient_id=patient_id, as_of_commit=commit_seq)
        return {"commit_seq": commit_seq, "evidence": evidence}

    def get_revision_for_authorization(
        self, principal: MedxPrincipal, *, revision_id: str
    ) -> dict[str, Any]:
        rev = self._store.get_revision(tenant_id=principal.tenant_id, revision_id=revision_id)
        principal.require_patient(str(rev["patient_id"]))
        return rev


@lru_cache(maxsize=1)
def get_profile_store() -> PatientEvidenceStore:
    return PatientEvidenceStore(resolve_profile_db_path())


@lru_cache(maxsize=1)
def get_patient_evidence_service() -> PatientEvidenceService:
    return PatientEvidenceService(get_profile_store())