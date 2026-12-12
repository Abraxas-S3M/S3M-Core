"""Register all knowledge connectors for MEDX."""

from __future__ import annotations

from typing import Dict, Optional

from src.medical.knowledge.config import KnowledgePlatformConfig, effective_ncbi_rate, load_knowledge_config
from src.medical.knowledge.connector import KnowledgeConnector
from src.medical.knowledge.connectors_impl import (
    ClinPgxConnector,
    ClinicalTrialsV2Connector,
    DailyMedConnector,
    DsldConnector,
    MedlinePlusConnectConnector,
    OpenFdaConnector,
    PmcOaConnector,
    PubMedConnector,
    PubTator3Connector,
    RxNormConnector,
    UsdaFdcConnector,
)
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.ratelimit import RateLimiterRegistry

# Plugin connectors (MX-47) — legacy rows in connectors_impl remain authoritative when both exist.
import src.medical.knowledge.connectors  # noqa: F401
from src.medical.knowledge.plugins import connector_class_for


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
        if source_id in ("pubmed", "pmc_oa", "pubtator3"):
            rate = effective_ncbi_rate(source_cfg, cfg)
        else:
            rate = source_cfg.rate_limit_per_second
        rate_registry.configure(source_id, rate)

    mapping: Dict[str, KnowledgeConnector] = {}
    for sid, scfg in cfg.sources.items():
        if sid == "pubmed":
            mapping[sid] = PubMedConnector(cfg=scfg, platform=cfg, egress=client)
        elif sid == "pmc_oa":
            mapping[sid] = PmcOaConnector(cfg=scfg, egress=client)
        elif sid == "pubtator3":
            mapping[sid] = PubTator3Connector(cfg=scfg, egress=client)
        elif sid == "clinicaltrials_v2":
            mapping[sid] = ClinicalTrialsV2Connector(cfg=scfg, egress=client)
        elif sid == "dailymed":
            mapping[sid] = DailyMedConnector(cfg=scfg, egress=client)
        elif sid == "rxnorm":
            mapping[sid] = RxNormConnector(cfg=scfg, egress=client)
        elif sid == "medlineplus_connect":
            mapping[sid] = MedlinePlusConnectConnector(cfg=scfg, egress=client)
        elif sid == "dsld":
            mapping[sid] = DsldConnector(cfg=scfg, egress=client)
        elif sid == "usda_fdc":
            mapping[sid] = UsdaFdcConnector(cfg=scfg, egress=client)
        elif sid == "openfda":
            mapping[sid] = OpenFdaConnector(cfg=scfg, egress=client)
        elif sid == "clinpgx":
            mapping[sid] = ClinPgxConnector(cfg=scfg, egress=client)

    for sid, scfg in cfg.sources.items():
        if sid in mapping:
            continue
        plugin_cls = connector_class_for(sid)
        if plugin_cls is None:
            continue
        if sid in ("clinvar",):
            mapping[sid] = plugin_cls(cfg=scfg, platform=cfg, egress=client)
        else:
            mapping[sid] = plugin_cls(cfg=scfg, egress=client)
    return mapping
