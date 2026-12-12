"""Emergency break-glass access — audited, time-boxed, privacy-officer notification."""

from __future__ import annotations

from functools import lru_cache
from typing import Optional

from src.medical.identity.config import load_identity_policy
from src.medical.identity.role_mapping import merge_patient_grants
from src.medical.identity.store import IdentityStore, get_identity_store
from src.medical.platform_hooks import append_audit, schedule_notification
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


class BreakGlassService:
    def __init__(self, store: Optional[IdentityStore] = None) -> None:
        self._store = store or get_identity_store()

    def activate(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        patient_id: str,
        reason: str,
        duration_minutes: Optional[int] = None,
    ) -> MedxWorkflowPrincipal:
        if not principal.has_capability(MedxCapability.READ):
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="MEDX read capability required for break-glass")
        pid = (patient_id or "").strip()
        text = (reason or "").strip()
        if not pid or len(text) < 8:
            from fastapi import HTTPException

            raise HTTPException(status_code=400, detail="break_glass_requires_patient_and_reason")
        policy = load_identity_policy()
        minutes = duration_minutes if duration_minutes is not None else policy.break_glass_minutes
        grant = self._store.create_break_glass(
            tenant_id=principal.tenant_id,
            actor_id=principal.actor_id,
            patient_id=pid,
            reason=text,
            duration_minutes=int(minutes),
        )
        append_audit(
            "identity",
            "break_glass_activated",
            {
                "severity": "high",
                "grant_id": grant.grant_id,
                "tenant_id": principal.tenant_id,
                "actor_id": principal.actor_id,
                "patient_id": pid,
                "reason": text,
                "expires_at": grant.expires_at,
            },
        )
        schedule_notification(
            tenant_id=principal.tenant_id,
            recipient_id=policy.privacy_officer_recipient,
            template_key="identity.break_glass",
            payload={
                "actor_id": principal.actor_id,
                "patient_id": pid,
                "grant_id": grant.grant_id,
                "reason": text,
            },
            domain="identity",
            critical=True,
        )
        return merge_patient_grants(principal, frozenset({pid}))

    def apply_active_grants(self, principal: MedxWorkflowPrincipal) -> MedxWorkflowPrincipal:
        grants = self._store.active_break_glass_for_actor(principal.tenant_id, principal.actor_id)
        if not grants:
            return principal
        patients = frozenset(g.patient_id for g in grants)
        return merge_patient_grants(principal, patients)


@lru_cache(maxsize=1)
def get_break_glass_service() -> BreakGlassService:
    return BreakGlassService()


def reset_break_glass_service_cache() -> None:
    get_break_glass_service.cache_clear()
