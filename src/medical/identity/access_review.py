"""Access recertification reports and inactive-account flagging."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from src.medical.access_lifecycle.service import MedxAccessLifecycleService
from src.medical.identity.config import load_identity_policy
from src.medical.identity.store import IdentityStore, get_identity_store


def _parse_iso(ts: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


class AccessReviewService:
    def __init__(
        self,
        *,
        identity_store: Optional[IdentityStore] = None,
        lifecycle: Optional[MedxAccessLifecycleService] = None,
    ) -> None:
        self._identity = identity_store or get_identity_store()
        self._lifecycle = lifecycle or MedxAccessLifecycleService()

    def tenant_active_grants_report(self, tenant_id: str) -> List[Dict[str, Any]]:
        from src.medical.workflow.principal import MedxWorkflowPrincipal
        from src.medical.workflow.capabilities import MedxCapability

        # Aggregate lifecycle grants for synthetic SCIM users in tenant.
        users = self._identity.list_scim_users(tenant_id=tenant_id)
        rows: List[Dict[str, Any]] = []
        for user in users:
            principal = MedxWorkflowPrincipal(
                actor_id=user.user_name,
                tenant_id=user.tenant_id,
                capabilities=frozenset({MedxCapability.READ}),
                patient_grants=frozenset({"*"}),
                source_grants=frozenset({"*"}),
                auth_source="scim_report",
            )
            effective = self._lifecycle.effective_grants(principal)
            rows.append(
                {
                    "user_name": user.user_name,
                    "external_id": user.external_id,
                    "active": user.active,
                    "grant_count": len(effective),
                    "grant_ids": [g.grant_id for g in effective],
                }
            )
        return rows

    def inactive_accounts(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        policy = load_identity_policy()
        cutoff = datetime.now(timezone.utc) - timedelta(days=policy.inactive_account_days)
        flagged: List[Dict[str, Any]] = []
        for user in self._identity.list_scim_users(tenant_id=tenant_id):
            last = _parse_iso(user.last_active_at)
            if last is None or last < cutoff:
                flagged.append(
                    {
                        "user_name": user.user_name,
                        "external_id": user.external_id,
                        "tenant_id": user.tenant_id,
                        "last_active_at": user.last_active_at,
                        "groups": json.loads(user.groups_json or "[]"),
                    }
                )
        return flagged

    def break_glass_review_queue(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        grants = self._identity.list_break_glass_reviews(tenant_id=tenant_id)
        return [
            {
                "grant_id": g.grant_id,
                "tenant_id": g.tenant_id,
                "actor_id": g.actor_id,
                "patient_id": g.patient_id,
                "reason": g.reason,
                "created_at": g.created_at,
                "expires_at": g.expires_at,
                "review_status": g.review_status,
            }
            for g in grants
        ]


@lru_cache(maxsize=1)
def get_access_review_service() -> AccessReviewService:
    return AccessReviewService()


def reset_access_review_service_cache() -> None:
    get_access_review_service.cache_clear()
