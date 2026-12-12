"""Register all knowledge connectors for MEDX."""

from __future__ import annotations

from typing import Dict, Optional

import src.medical.knowledge.connectors  # noqa: F401 — plug-in discovery

from src.medical.knowledge.config import KnowledgePlatformConfig, KnowledgeSourceConfig, effective_ncbi_rate, load_knowledge_config
from src.medical.knowledge.connector import KnowledgeConnector
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.plugins import get_connector_class, registered_connector_ids
from src.medical.knowledge.ratelimit import RateLimiterRegistry

_NCBI_RATE_SOURCES = frozenset({"pubmed", "pmc_oa", "pubtator3"})
_PLATFORM_SOURCES = frozenset({"pubmed", "pmc_oa"})
_GENOMICS_PLATFORM_SOURCES = frozenset({"clinvar"})


def _instantiate_connector(
    source_id: str,
    scfg: KnowledgeSourceConfig,
    *,
    platform: KnowledgePlatformConfig,
    egress: KnowledgeEgressClient,
) -> KnowledgeConnector:
    cls = get_connector_class(source_id)
    if source_id in _PLATFORM_SOURCES | _GENOMICS_PLATFORM_SOURCES:
        return cls(cfg=scfg, platform=platform, egress=egress)
    return cls(cfg=scfg, egress=egress)


def build_connectors(
    *,
    platform: Optional[KnowledgePlatformConfig] = None,
    egress: Optional[KnowledgeEgressClient] = None,
    limiters: Optional[RateLimiterRegistry] = None,
) -> Dict[str, KnowledgeConnector]:
    cfg = platform or load_knowledge_config()
    client = egress or KnowledgeEgressClient(cfg.all_allowed_hosts)
    rate_registry = limiters or RateLimiterRegistry()
    for source_id, source_cfg in cfg.sources.items():
        if source_id in _NCBI_RATE_SOURCES:
            rate = effective_ncbi_rate(source_cfg, cfg)
        else:
            rate = source_cfg.rate_limit_per_second
        rate_registry.configure(source_id, rate)

    registered = registered_connector_ids()
    mapping: Dict[str, KnowledgeConnector] = {}
    for sid, scfg in cfg.sources.items():
        if scfg.managed_by and scfg.managed_by != "knowledge":
            continue  # built by its owning subsystem (e.g. TerminologyService), still listed with tier/licence
        if sid not in registered:
            raise KeyError(f"no connector plug-in registered for configured source: {sid}")
        mapping[sid] = _instantiate_connector(sid, scfg, platform=cfg, egress=client)
    return mapping
