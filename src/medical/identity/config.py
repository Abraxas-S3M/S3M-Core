"""Load enterprise identity policy — fail closed when mapping is missing."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from src.medical.workflow.capabilities import MedxCapability, normalize_capabilities

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_POLICY = _REPO / "configs" / "medical" / "identity.yaml"


@dataclass(frozen=True)
class RoleMappingRule:
    rule_id: str
    match_groups: frozenset[str]
    tenant_id: str
    actor_id_from_claim: str
    capabilities: frozenset[MedxCapability]
    patient_grants: frozenset[str]
    source_grants: frozenset[str]


@dataclass(frozen=True)
class IdentityPolicy:
    cookie_name: str
    idle_timeout_minutes: int
    absolute_timeout_hours: int
    secure_cookie: bool
    same_site: str
    mfa_required_capabilities: frozenset[MedxCapability]
    mfa_accepted_amr: frozenset[str]
    mfa_min_acr_values: frozenset[str]
    oidc_enabled: bool
    oidc_issuer: str
    oidc_client_id: str
    oidc_client_secret_env: str
    oidc_redirect_path: str
    oidc_scopes: List[str]
    saml_enabled: bool
    saml_sp_entity_id: str
    saml_acs_path: str
    x509_enabled: bool
    client_cert_header: str
    trusted_proxy_cidrs: List[str]
    ca_bundle_path: str
    edipi_oid: str
    upn_san: bool
    break_glass_minutes: int
    privacy_officer_recipient: str
    scim_enabled: bool
    scim_bearer_token_env: str
    inactive_account_days: int
    role_mappings: List[RoleMappingRule]
    raw: Dict[str, Any] = field(repr=False, default_factory=dict)

    def oidc_client_secret(self) -> str:
        return (os.environ.get(self.oidc_client_secret_env) or "").strip()

    def scim_bearer_token(self) -> str:
        return (os.environ.get(self.scim_bearer_token_env) or "").strip()


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _parse_role_mappings(items: object) -> List[RoleMappingRule]:
    if not isinstance(items, list):
        return []
    out: List[RoleMappingRule] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        rid = str(raw.get("id") or "").strip()
        tenant = str(raw.get("tenant_id") or "").strip()
        if not rid or not tenant:
            continue
        groups = raw.get("match_groups") or []
        if not isinstance(groups, (list, tuple)):
            groups = []
        caps = normalize_capabilities(raw.get("capabilities") or [])
        if not caps:
            continue
        patients = raw.get("patient_grants") or []
        sources = raw.get("source_grants") or []
        out.append(
            RoleMappingRule(
                rule_id=rid,
                match_groups=frozenset(str(g).strip().lower() for g in groups if str(g).strip()),
                tenant_id=tenant,
                actor_id_from_claim=str(raw.get("actor_id_from_claim") or "sub").strip() or "sub",
                capabilities=caps,
                patient_grants=frozenset(str(p).strip() for p in patients if str(p).strip()),
                source_grants=frozenset(str(s).strip() for s in sources if str(s).strip()),
            )
        )
    return out


@lru_cache(maxsize=4)
def load_identity_policy(path: Optional[str] = None) -> IdentityPolicy:
    env_path = (os.environ.get("S3M_MEDX_IDENTITY_POLICY") or "").strip()
    resolved = path or env_path or str(_DEFAULT_POLICY)
    data = _load_yaml(Path(resolved))
    session = data.get("session") or {}
    oidc = data.get("oidc") or {}
    saml = data.get("saml") or {}
    x509 = data.get("x509") or {}
    bg = data.get("break_glass") or {}
    scim = data.get("scim") or {}
    mfa_caps = normalize_capabilities(data.get("mfa_required_capabilities") or [])
    amr = data.get("mfa_accepted_amr") or []
    acr = data.get("mfa_min_acr_values") or []
    return IdentityPolicy(
        cookie_name=str(session.get("cookie_name") or "medx_session"),
        idle_timeout_minutes=int(session.get("idle_timeout_minutes") or 15),
        absolute_timeout_hours=int(session.get("absolute_timeout_hours") or 12),
        secure_cookie=bool(session.get("secure_cookie", True)),
        same_site=str(session.get("same_site") or "lax").lower(),
        mfa_required_capabilities=mfa_caps,
        mfa_accepted_amr=frozenset(str(a).strip().lower() for a in amr if str(a).strip()),
        mfa_min_acr_values=frozenset(str(a).strip() for a in acr if str(a).strip()),
        oidc_enabled=bool(oidc.get("enabled")),
        oidc_issuer=str(oidc.get("issuer") or "").strip().rstrip("/"),
        oidc_client_id=str(oidc.get("client_id") or "").strip(),
        oidc_client_secret_env=str(oidc.get("client_secret_env") or "S3M_MEDX_OIDC_CLIENT_SECRET"),
        oidc_redirect_path=str(oidc.get("redirect_path") or "/api/medical/identity/oidc/callback"),
        oidc_scopes=[str(s) for s in (oidc.get("scopes") or ["openid", "profile"])],
        saml_enabled=bool(saml.get("enabled")),
        saml_sp_entity_id=str(saml.get("sp_entity_id") or "").strip(),
        saml_acs_path=str(saml.get("acs_path") or "/api/medical/identity/saml/acs"),
        x509_enabled=bool(x509.get("enabled")),
        client_cert_header=str(x509.get("client_cert_header") or "X-SSL-Client-Cert"),
        trusted_proxy_cidrs=[str(c) for c in (x509.get("trusted_proxy_cidrs") or [])],
        ca_bundle_path=str(x509.get("ca_bundle_path") or ""),
        edipi_oid=str(x509.get("edipi_oid") or "2.16.840.1.101.3.6.9.1"),
        upn_san=bool(x509.get("upn_san", True)),
        break_glass_minutes=int(bg.get("default_duration_minutes") or 60),
        privacy_officer_recipient=str(bg.get("privacy_officer_recipient") or "privacy-officer"),
        scim_enabled=bool(scim.get("enabled")),
        scim_bearer_token_env=str(scim.get("bearer_token_env") or "S3M_MEDX_SCIM_BEARER_TOKEN"),
        inactive_account_days=int(data.get("inactive_account_days") or 90),
        role_mappings=_parse_role_mappings(data.get("role_mappings")),
        raw=data,
    )


def reset_identity_policy_cache() -> None:
    load_identity_policy.cache_clear()
