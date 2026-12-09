"""Workflow-facing specialist routing helpers."""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, Optional

from src.medical.persistence.store import MedxPersistenceStore, get_medx_store
from src.medical.task_router.models import MedxSpecialistTaskRequest, default_policy_version
from src.medical.task_router.router import MedxTaskRouter
from src.medical.workflow.principal import MedxWorkflowPrincipal


def register_trusted_snapshot(
    store: MedxPersistenceStore,
    *,
    snapshot_id: str,
    tenant_id: str,
    patient_id: str,
    modalities: list[str],
    source_revision_keys: list[str],
    payload: Optional[Dict[str, Any]] = None,
    source_ids: Optional[list[str]] = None,
) -> Dict[str, Any]:
    body = {
        "modalities": modalities,
        "source_revision_keys": source_revision_keys,
        "payload": dict(payload or {}),
        "synthetic_only": True,
    }
    if source_ids:
        body["source_ids"] = source_ids
    with store.transaction() as conn:
        store.upsert_evidence_snapshot(
            conn,
            snapshot_id=snapshot_id,
            tenant_id=tenant_id,
            patient_id=patient_id,
            snapshot=body,
        )
    return {"snapshot_id": snapshot_id, "registered": True}


def route_specialist_task(
    *,
    principal: MedxWorkflowPrincipal,
    task_id: str,
    purpose: str,
    authorized_snapshot_id: str,
    patient_id: str,
    available_modalities: list[str],
    task_params: Optional[Dict[str, Any]] = None,
    preferred_producer_id: Optional[str] = None,
    store: Optional[MedxPersistenceStore] = None,
    router: Optional[MedxTaskRouter] = None,
    force_primary_timeout: bool = False,
) -> Dict[str, Any]:
    medx_store = store or get_medx_store()
    task_router = router or MedxTaskRouter(store=medx_store)
    request = MedxSpecialistTaskRequest(
        task_id=task_id,
        purpose=purpose,
        authorized_snapshot_id=authorized_snapshot_id,
        available_modalities=frozenset(available_modalities),
        policy_version=default_policy_version(),
        tenant_id=principal.tenant_id,
        patient_id=patient_id,
        task_params=dict(task_params or {}),
        preferred_producer_id=preferred_producer_id,
    )
    return task_router.route(request, principal=principal, force_primary_timeout=force_primary_timeout)