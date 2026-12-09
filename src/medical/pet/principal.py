"""Server-derived MEDX principal — tenant scope and authorized patient bindings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Iterable, Optional


@dataclass(frozen=True)
class MedxPrincipal:
    """Caller identity resolved before any clinical persistence or workflow response."""

    tenant_id: str
    actor_id: str
    allowed_patient_ids: FrozenSet[str]
    role: str = "clinician"

    def may_access_patient(self, patient_id: str) -> bool:
        if not patient_id:
            return False
        if "*" in self.allowed_patient_ids:
            return True
        return patient_id in self.allowed_patient_ids

    def require_patient(self, patient_id: str) -> None:
        from src.medical.pet.errors import MedxPetForbiddenError

        if not self.may_access_patient(patient_id):
            raise MedxPetForbiddenError(
                f"patient {patient_id!r} not authorized for tenant {self.tenant_id!r}"
            )

    @classmethod
    def from_headers(
        cls,
        *,
        tenant_id: Optional[str],
        actor_id: Optional[str],
        patient_scope: Optional[str],
        role: Optional[str] = None,
    ) -> MedxPrincipal:
        tenant = (tenant_id or "").strip()
        actor = (actor_id or "").strip()
        if not tenant or not actor:
            from src.medical.pet.errors import MedxPetForbiddenError

            raise MedxPetForbiddenError("missing tenant or actor on MEDX principal")
        scope_raw = (patient_scope or "*").strip()
        if scope_raw == "*":
            allowed: FrozenSet[str] = frozenset({"*"})
        else:
            parts = {p.strip() for p in scope_raw.split(",") if p.strip()}
            allowed = frozenset(parts)
        return cls(
            tenant_id=tenant,
            actor_id=actor,
            allowed_patient_ids=allowed,
            role=(role or "clinician").strip().lower(),
        )

    @classmethod
    def demo(cls, *, tenant_id: str = "tenant-demo", patient_id: str = "patient-demo") -> MedxPrincipal:
        return cls(
            tenant_id=tenant_id,
            actor_id="actor-demo",
            allowed_patient_ids=frozenset({patient_id}),
            role="clinician",
        )

    def filter_patients(self, patient_ids: Iterable[str]) -> list[str]:
        if "*" in self.allowed_patient_ids:
            return list(patient_ids)
        return [pid for pid in patient_ids if pid in self.allowed_patient_ids]