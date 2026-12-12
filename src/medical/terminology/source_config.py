"""Load terminology knowledge fragments (MX-47 directory layout, MX-48 loader)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Literal, Optional

import yaml

_REPO = Path(__file__).resolve().parents[3]
_FRAGMENT_DIR = _REPO / "configs" / "medical" / "knowledge_sources.d"
_DEPLOYMENT_PATH = _REPO / "configs" / "medical" / "terminology_deployment.yaml"

CommercialUse = Literal["allowed", "requires_licence", "non_commercial", "unknown"]
SourceTier = Literal["tier_a_public", "tier_b_registered", "tier_c_licensed", "tier_d_operator"]


@dataclass(frozen=True)
class TerminologySourceConfig:
    source_id: str
    display_name: str
    allowed_hosts: frozenset[str]
    base_url: str
    licence: str
    commercial_use: CommercialUse
    attribution: Optional[str]
    tier: SourceTier
    cache_ttl_seconds: int
    record_id_kind: str
    enabled: bool
    licence_cleared: bool
    api_key_env: Optional[str] = None
    client_id_env: Optional[str] = None
    client_secret_env: Optional[str] = None
    username_env: Optional[str] = None
    password_env: Optional[str] = None
    requires_snomed_licence: bool = False


@dataclass(frozen=True)
class TerminologyDeploymentConfig:
    snomed_licensed: bool
    licence_cleared_overrides: Dict[str, bool]


def _commercial(raw: Any) -> CommercialUse:
    token = str(raw or "unknown").strip().lower()
    if token in ("allowed", "requires_licence", "non_commercial", "unknown"):
        return token  # type: ignore[return-value]
    return "unknown"


def _tier(raw: Any) -> SourceTier:
    token = str(raw or "tier_a_public").strip().lower()
    if token in ("tier_a_public", "tier_b_registered", "tier_c_licensed", "tier_d_operator"):
        return token  # type: ignore[return-value]
    return "tier_a_public"


def load_deployment_config() -> TerminologyDeploymentConfig:
    if not _DEPLOYMENT_PATH.is_file():
        return TerminologyDeploymentConfig(snomed_licensed=False, licence_cleared_overrides={})
    doc = yaml.safe_load(_DEPLOYMENT_PATH.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        return TerminologyDeploymentConfig(snomed_licensed=False, licence_cleared_overrides={})
    overrides: Dict[str, bool] = {}
    for sid, flag in (doc.get("licence_cleared") or {}).items():
        overrides[str(sid)] = bool(flag)
    return TerminologyDeploymentConfig(
        snomed_licensed=bool(doc.get("snomed_licensed")),
        licence_cleared_overrides=overrides,
    )


def load_terminology_source_fragments() -> Dict[str, TerminologySourceConfig]:
    sources: Dict[str, TerminologySourceConfig] = {}
    if not _FRAGMENT_DIR.is_dir():
        return sources
    paths = sorted(_FRAGMENT_DIR.glob("*.yaml"))
    for path in paths:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            continue
        source_id = str(doc.get("source_id") or path.stem)
        allowed = frozenset(str(h).strip().lower() for h in (doc.get("allowed_hosts") or []) if str(h).strip())
        base = str(doc.get("base_url") or "").rstrip("/") + "/"
        sources[source_id] = TerminologySourceConfig(
            source_id=source_id,
            display_name=str(doc.get("display_name") or source_id),
            allowed_hosts=allowed,
            base_url=base,
            licence=str(doc.get("licence") or ""),
            commercial_use=_commercial(doc.get("commercial_use")),
            attribution=(str(doc["attribution"]) if doc.get("attribution") else None),
            tier=_tier(doc.get("tier")),
            cache_ttl_seconds=int(doc.get("cache_ttl_seconds") or 86400),
            record_id_kind=str(doc.get("record_id_kind") or "code"),
            enabled=bool(doc.get("enabled", True)),
            licence_cleared=bool(doc.get("licence_cleared")),
            api_key_env=(str(doc["api_key_env"]) if doc.get("api_key_env") else None),
            client_id_env=(str(doc["client_id_env"]) if doc.get("client_id_env") else None),
            client_secret_env=(str(doc["client_secret_env"]) if doc.get("client_secret_env") else None),
            username_env=(str(doc["username_env"]) if doc.get("username_env") else None),
            password_env=(str(doc["password_env"]) if doc.get("password_env") else None),
            requires_snomed_licence=bool(doc.get("requires_snomed_licence")),
        )
    return sources


def _live_egress_requested() -> bool:
    return os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") == "1"


def source_is_operable(
    cfg: TerminologySourceConfig,
    *,
    deployment: TerminologyDeploymentConfig,
    require_live_credentials: bool | None = None,
) -> bool:
    """Licence gate — non-allowed commercial use stays disabled until operator clearance."""
    if not cfg.enabled:
        return False
    cleared = cfg.licence_cleared or deployment.licence_cleared_overrides.get(cfg.source_id, False)
    if cfg.commercial_use == "requires_licence" and not cleared:
        return False
    if cfg.commercial_use == "non_commercial" and not cleared:
        return False
    if cfg.requires_snomed_licence and not deployment.snomed_licensed:
        return False
    live = _live_egress_requested() if require_live_credentials is None else bool(require_live_credentials)
    if not live:
        return True
    if cfg.api_key_env and not (os.environ.get(cfg.api_key_env) or "").strip():
        return False
    if cfg.client_id_env and not (os.environ.get(cfg.client_id_env) or "").strip():
        return False
    if cfg.client_secret_env and not (os.environ.get(cfg.client_secret_env) or "").strip():
        return False
    if cfg.username_env and not (os.environ.get(cfg.username_env) or "").strip():
        return False
    if cfg.password_env and not (os.environ.get(cfg.password_env) or "").strip():
        return False
    return True


def all_allowed_hosts(sources: Dict[str, TerminologySourceConfig]) -> frozenset[str]:
    hosts: set[str] = set()
    for scfg in sources.values():
        hosts |= set(scfg.allowed_hosts)
    return frozenset(hosts)
