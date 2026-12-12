"""Load medx_knowledge_sources.yaml — fails closed on missing file in production paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Literal, Mapping, Optional

import yaml

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_PATH = _REPO / "configs" / "medical" / "medx_knowledge_sources.yaml"
_FRAGMENT_DIR = _REPO / "configs" / "medical" / "knowledge_sources.d"

CommercialUse = Literal["allowed", "requires_licence", "non_commercial", "unknown"]
SourceTier = Literal["T1", "T2", "T3", "T4", "T5"]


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
    credentials_env: Optional[str] = None
    licence_ref: Optional[str] = None
    tier: SourceTier = "T4"
    commercial_use: CommercialUse = "unknown"
    licence_cleared: bool = False
    enabled: bool = True
    default_genome_build: str = "GRCh38"
    # Sources owned by another subsystem (e.g. "terminology") are listed here but built by their owner.
    managed_by: Optional[str] = None


@dataclass(frozen=True)
class KnowledgePlatformConfig:
    sources: Dict[str, KnowledgeSourceConfig]
    all_allowed_hosts: frozenset[str]
    module_backends: Dict[str, str]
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


def _commercial_use(raw: Mapping[str, Any]) -> CommercialUse:
    raw_val = raw.get("commercial_use")
    if isinstance(raw_val, bool):
        return "allowed" if raw_val else "non_commercial"
    value = str(raw_val or "unknown").strip().lower()
    if value in ("allowed", "requires_licence", "non_commercial", "unknown", "true"):
        if value == "true":
            return "allowed"
        return value  # type: ignore[return-value]
    if value in ("false", "0", "no"):
        return "non_commercial"
    return "unknown"


def _source_tier(raw: Mapping[str, Any]) -> SourceTier:
    value = str(raw.get("tier") or "T4").strip().lower()
    aliases = {
        "reference_ontology": "T2",
        "phenotype_similarity_api": "T4",
        "rare_disease_catalogue": "T2",
        # MX-48 terminology access tiers are reference vocabularies in the T-scheme.
        "tier_a_public": "T2",
        "tier_b_registered": "T2",
        "tier_c_licensed": "T2",
        "tier_d_operator": "T2",
        "t1": "T1",
        "t2": "T2",
        "t3": "T3",
        "t4": "T4",
        "t5": "T5",
    }
    if value in aliases:
        return aliases[value]  # type: ignore[return-value]
    upper = value.upper()
    if upper in ("T1", "T2", "T3", "T4", "T5"):
        return upper  # type: ignore[return-value]
    return "T4"


def _source_enabled(raw: Mapping[str, Any]) -> bool:
    explicit = raw.get("enabled")
    if explicit is not None and not bool(explicit):
        return False
    commercial = _commercial_use(raw)
    cleared = bool(raw.get("licence_cleared"))
    if commercial == "allowed":
        return True
    # requires_licence, non_commercial and unknown all stay off until an operator clears them (MX-47 rule).
    return cleared


def _merge_yaml_fragments(main: Mapping[str, Any], fragments: list[Mapping[str, Any]]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(main)
    sources: dict[str, Any] = dict(merged.get("sources") or {})
    backends: dict[str, Any] = dict(merged.get("module_backends") or {})
    for frag in fragments:
        if not isinstance(frag, dict):
            continue
        if frag.get("source_id") and isinstance(frag.get("source"), dict):
            sid = str(frag["source_id"]).strip()
            if sid in sources:
                raise ValueError(f"duplicate knowledge source id across config fragments: {sid}")
            sources[sid] = frag["source"]
            continue
        for sid, block in (frag.get("sources") or {}).items():
            if sid in sources:
                raise ValueError(f"duplicate knowledge source id across config fragments: {sid}")
            sources[sid] = block
        for mod, block in (frag.get("module_backends") or {}).items():
            if mod in backends:
                raise ValueError(f"duplicate module_backends key across config fragments: {mod}")
            backends[mod] = block
    merged["sources"] = sources
    merged["module_backends"] = backends
    return merged


def _merge_source_fragments(sources_doc: Dict[str, Any], frag_dir: Path) -> Dict[str, Any]:
    if not frag_dir.is_dir():
        return sources_doc
    merged = dict(sources_doc)
    for path in sorted(frag_dir.glob("*.yaml")):
        fragment = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(fragment, dict):
            continue
        if fragment.get("sources") or fragment.get("module_backends"):
            continue
        sid = str(fragment.get("source_id") or path.stem).strip()
        block = fragment.get("source") if isinstance(fragment.get("source"), dict) else fragment
        if not isinstance(block, dict):
            continue
        if sid in merged:
            raise ValueError(f"duplicate knowledge source id across config fragments: {sid}")
        merged[sid] = block
    return merged


def _load_fragment_docs(frag_dir: Path) -> list[Mapping[str, Any]]:
    if not frag_dir.is_dir():
        return []
    docs: list[Mapping[str, Any]] = []
    for path in sorted(frag_dir.glob("*.yaml")):
        frag = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(frag, dict) and (frag.get("sources") or frag.get("module_backends")):
            docs.append(frag)
    return docs


def _source_config_from_raw(
    source_id: str,
    raw: Mapping[str, Any],
    *,
    default_ttl: int,
) -> KnowledgeSourceConfig:
    allowed = frozenset(str(h).strip().lower() for h in (raw.get("allowed_hosts") or []) if str(h).strip())
    cred_env = raw.get("credentials_env") or raw.get("api_key_env")
    return KnowledgeSourceConfig(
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
        licence_ref=(str(raw["licence_ref"]) if raw.get("licence_ref") else None),
        api_key_env=(str(raw["api_key_env"]) if raw.get("api_key_env") else None),
        credentials_env=(str(cred_env) if cred_env else None),
        tier=_source_tier(raw),
        commercial_use=_commercial_use(raw),
        licence_cleared=bool(raw.get("licence_cleared")),
        enabled=_source_enabled(raw),
        default_genome_build=str(raw.get("default_genome_build") or "GRCh38"),
        managed_by=(str(raw["managed_by"]).strip() if raw.get("managed_by") else None),
    )


def load_knowledge_config(path: Optional[Path] = None) -> KnowledgePlatformConfig:
    cfg_path = path or _DEFAULT_PATH
    main_doc = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(main_doc, dict):
        raise ValueError(f"invalid knowledge config: {cfg_path}")
    frag_dir = _FRAGMENT_DIR if path is None else cfg_path.parent / "knowledge_sources.d"
    doc = _merge_yaml_fragments(main_doc, _load_fragment_docs(frag_dir))
    defaults = doc.get("defaults") or {}
    default_ttl = int(defaults.get("cache_ttl_seconds") or 86400)
    sources_doc = _merge_source_fragments(doc.get("sources") or {}, frag_dir)
    sources: Dict[str, KnowledgeSourceConfig] = {}
    hosts: set[str] = set()
    backends_doc = doc.get("module_backends") or {}
    module_backends: Dict[str, str] = {}
    if isinstance(backends_doc, dict):
        for mod, block in backends_doc.items():
            mode = "fixture"
            if isinstance(block, dict):
                mode = str(block.get("knowledge_backend") or "fixture").strip().lower()
            module_backends[str(mod)] = "live" if mode == "live" else "fixture"

    for source_id, raw in sources_doc.items():
        if not isinstance(raw, dict):
            continue
        scfg = _source_config_from_raw(source_id, raw, default_ttl=default_ttl)
        if not scfg.enabled:
            continue
        hosts |= scfg.allowed_hosts
        sources[source_id] = scfg
    return KnowledgePlatformConfig(
        sources=sources,
        all_allowed_hosts=frozenset(hosts),
        module_backends=module_backends,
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
