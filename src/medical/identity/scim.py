"""Minimal SCIM 2.0 Users and Groups provisioning (synthetic tenant isolation)."""

from __future__ import annotations

import json
import secrets
from typing import Any, Dict, Optional

from src.medical.identity.config import load_identity_policy
from src.medical.identity.store import IdentityStore, get_identity_store


class ScimError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class ScimService:
    def __init__(self, store: Optional[IdentityStore] = None) -> None:
        self._store = store or get_identity_store()

    def _require_enabled(self) -> None:
        if not load_identity_policy().scim_enabled:
            raise ScimError(404, "scim_disabled")

    def list_users(self, *, tenant_filter: Optional[str] = None) -> Dict[str, Any]:
        self._require_enabled()
        resources = []
        for user in self._store.list_scim_users(tenant_id=tenant_filter):
            resources.append(self._user_resource(user))
        return {
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
            "totalResults": len(resources),
            "Resources": resources,
        }

    def create_user(self, body: Dict[str, Any]) -> Dict[str, Any]:
        self._require_enabled()
        ext = str(body.get("externalId") or body.get("userName") or "").strip()
        user_name = str(body.get("userName") or ext).strip()
        active = bool(body.get("active", True))
        tenant = str((body.get("urn:medx:tenantId") or body.get("tenant_id") or "synthetic-tenant-a")).strip()
        groups = [str(g) for g in (body.get("groups") or []) if str(g).strip()]
        if not ext or not user_name:
            raise ScimError(400, "missing_user_identity")
        record = self._store.upsert_scim_user(
            external_id=ext,
            user_name=user_name,
            active=active,
            tenant_id=tenant,
            groups=groups,
        )
        return self._user_resource(record)

    def patch_user_active(self, user_id: str, active: bool) -> Dict[str, Any]:
        self._require_enabled()
        if not self._store.set_user_active(user_id, active):
            raise ScimError(404, "user_not_found")
        for user in self._store.list_scim_users():
            if user.user_id == user_id:
                return self._user_resource(user)
        raise ScimError(404, "user_not_found")

    def list_groups(self) -> Dict[str, Any]:
        self._require_enabled()
        return {
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
            "totalResults": 0,
            "Resources": [],
        }

    def _user_resource(self, record: Any) -> Dict[str, Any]:
        return {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "id": record.user_id,
            "externalId": record.external_id,
            "userName": record.user_name,
            "active": record.active,
            "urn:medx:tenantId": record.tenant_id,
            "groups": json.loads(record.groups_json or "[]"),
        }


def authorize_scim_request(authorization_header: str) -> None:
    policy = load_identity_policy()
    if not policy.scim_enabled:
        raise ScimError(404, "scim_disabled")
    expected = policy.scim_bearer_token()
    if not expected:
        raise ScimError(503, "scim_token_unconfigured")
    token = ""
    if authorization_header.lower().startswith("bearer "):
        token = authorization_header[7:].strip()
    if not secrets.compare_digest(token, expected):
        raise ScimError(401, "scim_unauthorized")
