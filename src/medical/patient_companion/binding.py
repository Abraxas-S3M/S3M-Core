"""Verified fixture patient bindings — companion actors never trust browser patient_id."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException

from src.medical.patient_companion.constants import VERIFIED_BINDING_DEMO
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass(frozen=True)
class VerifiedPatientBinding:
    binding_id: str
    tenant_id: str
    patient_id: str
    actor_id: str


def migrate_binding_schema() -> None:
    migrate_schema()
    conn = get_medx_workflow_connection()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_verified_patient_binding (
            binding_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            actor_id TEXT NOT NULL UNIQUE,
            patient_id TEXT NOT NULL,
            verified_at TEXT NOT NULL,
            synthetic_label TEXT NOT NULL,
            FOREIGN KEY (patient_id) REFERENCES medx_patient(patient_id)
        );
        """
    )
    conn.commit()


def upsert_verified_binding(
    *,
    binding_id: str,
    tenant_id: str,
    actor_id: str,
    patient_id: str,
    verified_at: str,
) -> None:
    migrate_binding_schema()
    conn = get_medx_workflow_connection()
    conn.execute(
        """
        INSERT INTO medx_verified_patient_binding
            (binding_id, tenant_id, actor_id, patient_id, verified_at, synthetic_label)
        VALUES (?, ?, ?, ?, ?, 'SYNTHETIC_VERIFIED_BINDING')
        ON CONFLICT(actor_id) DO UPDATE SET
            patient_id=excluded.patient_id,
            tenant_id=excluded.tenant_id,
            binding_id=excluded.binding_id,
            verified_at=excluded.verified_at;
        """,
        (binding_id, tenant_id, actor_id, patient_id, verified_at),
    )
    conn.commit()


def resolve_verified_binding(principal: MedxWorkflowPrincipal) -> VerifiedPatientBinding:
    """Fail closed when actor lacks patient-contribute or has no server binding row."""
    if not principal.has_capability(MedxCapability.PATIENT_CONTRIBUTE):
        raise HTTPException(status_code=403, detail="patient_contribute_capability_required")
    migrate_binding_schema()
    row = get_medx_workflow_connection().execute(
        """
        SELECT binding_id, tenant_id, actor_id, patient_id
        FROM medx_verified_patient_binding
        WHERE actor_id=? AND tenant_id=?;
        """,
        (principal.actor_id, principal.tenant_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=403, detail="no_verified_patient_binding")
    return VerifiedPatientBinding(
        binding_id=str(row["binding_id"]),
        tenant_id=str(row["tenant_id"]),
        patient_id=str(row["patient_id"]),
        actor_id=str(row["actor_id"]),
    )


def assert_patient_scope(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    """Clinician/read paths still use grant lists; companion actors use binding only."""
    if principal.has_capability(MedxCapability.PATIENT_CONTRIBUTE):
        binding = resolve_verified_binding(principal)
        if binding.patient_id != (patient_id or "").strip():
            raise HTTPException(status_code=403, detail="patient_outside_verified_binding")
        return
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="Patient access denied")


def default_demo_binding_id() -> str:
    return VERIFIED_BINDING_DEMO


def seed_companion_binding_for_demo_patient(*, patient_id: str, tenant_id: str) -> dict[str, str]:
    """Called from workflow demo seed once patient row exists — no circular imports."""
    from datetime import datetime, timezone

    from src.medical.patient_companion.constants import DEMO_PATIENT_ACTOR_ID

    verified_at = datetime.now(timezone.utc).isoformat()
    upsert_verified_binding(
        binding_id=VERIFIED_BINDING_DEMO,
        tenant_id=tenant_id,
        actor_id=DEMO_PATIENT_ACTOR_ID,
        patient_id=patient_id,
        verified_at=verified_at,
    )
    return {
        "binding_id": VERIFIED_BINDING_DEMO,
        "patient_id": patient_id,
        "actor_id": DEMO_PATIENT_ACTOR_ID,
    }