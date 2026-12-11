"""Load medx_knowledge_sources.yaml — fails closed on missing file in production paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import yaml

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_PATH = _REPO / "configs" / "medical" / "medx_knowledge_sources.yaml"


@dataclass(frozen=True)
class KnowledgeSourceConfig:
    source_id: str
    display_name: str
    allowed_hosts: frozenset[str]
    base_url: str
    licence: str
    cache_ttl_seconds: int
    rate_limit_per_second: float
    rate_limit_per_second_with_api_key: Optional[float]
    record_id_kind: str
    attribution: Optional[str] = None
    api_key_env: Optional[str] = None


@dataclass(frozen=True)
class KnowledgePlatformConfig:
    sources: Dict[str, KnowledgeSourceConfig]
    all_allowed_hosts: frozenset[str]
    ncbi_tool_env: str
    ncbi_email_env: str
    ncbi_api_key_env: str
    default_cache_ttl_seconds: int


def _float_rate(raw: Mapping[str, Any], key: str, default: float) -> float:
    val = raw.get(key, default)
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def load_knowledge_config(path: Optional[Path] = None) -> KnowledgePlatformConfig:
    cfg_path = path or _DEFAULT_PATH
    doc = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"invalid knowledge config: {cfg_path}")
    defaults = doc.get("defaults") or {}
    default_ttl = int(defaults.get("cache_ttl_seconds") or 86400)
    sources_doc = doc.get("sources") or {}
    sources: Dict[str, KnowledgeSourceConfig] = {}
    hosts: set[str] = set()
    for source_id, raw in sources_doc.items():
        if not isinstance(raw, dict):
            continue
        allowed = frozenset(str(h).strip().lower() for h in (raw.get("allowed_hosts") or []) if str(h).strip())
        hosts |= allowed
        sources[source_id] = KnowledgeSourceConfig(
            source_id=source_id,
            display_name=str(raw.get("display_name") or source_id),
            allowed_hosts=allowed,
            base_url=str(raw.get("base_url") or "").rstrip("/") + "/",
            licence=str(raw.get("licence") or ""),
            cache_ttl_seconds=int(raw.get("cache_ttl_seconds") or default_ttl),
            rate_limit_per_second=_float_rate(raw, "rate_limit_per_second", 3.0),
            rate_limit_per_second_with_api_key=(
                _float_rate(raw, "rate_limit_per_second_with_api_key", 0.0) or None
            ),
            record_id_kind=str(raw.get("record_id_kind") or "id"),
            attribution=(str(raw["attribution"]) if raw.get("attribution") else None),
            api_key_env=(str(raw["api_key_env"]) if raw.get("api_key_env") else None),
        )
    return KnowledgePlatformConfig(
        sources=sources,
        all_allowed_hosts=frozenset(hosts),
        ncbi_tool_env=str(defaults.get("ncbi_tool_env") or "NCBI_TOOL"),
        ncbi_email_env=str(defaults.get("ncbi_email_env") or "NCBI_EMAIL"),
        ncbi_api_key_env=str(defaults.get("ncbi_api_key_env") or "NCBI_API_KEY"),
        default_cache_ttl_seconds=default_ttl,
    )


def effective_ncbi_rate(cfg: KnowledgeSourceConfig, platform: KnowledgePlatformConfig) -> float:
    key = (os.environ.get(platform.ncbi_api_key_env) or "").strip()
    if key and cfg.rate_limit_per_second_with_api_key:
        return cfg.rate_limit_per_second_with_api_key
    return cfg.rate_limit_per_second


def ncbi_request_params(platform: KnowledgePlatformConfig) -> Dict[str, str]:
    """NCBI requires tool+email; api_key optional — all from environment."""
    tool = (os.environ.get(platform.ncbi_tool_env) or "medx_synthetic").strip()
    email = (os.environ.get(platform.ncbi_email_env) or "medx-synthetic@example.invalid").strip()
    params: Dict[str, str] = {"tool": tool, "email": email}
    api_key = (os.environ.get(platform.ncbi_api_key_env) or "").strip()
    if api_key:
        params["api_key"] = api_key
    return params
