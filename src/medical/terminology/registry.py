"""Wire terminology connectors from knowledge_sources.d fragments."""

from __future__ import annotations

from typing import Dict, Optional

from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.terminology.connectors.base import TerminologyKnowledgeConnector
from src.medical.terminology import connectors as _connectors  # noqa: F401 — registration side effect
from src.medical.terminology.egress import TerminologyEgressClient
from src.medical.terminology.knowledge_plugins import local_connector_types
from src.medical.terminology.source_config import (
    TerminologyDeploymentConfig,
    TerminologySourceConfig,
    all_allowed_hosts,
    load_deployment_config,
    load_terminology_source_fragments,
    source_is_operable,
)


def build_terminology_connectors(
    *,
    fragments: Optional[Dict[str, TerminologySourceConfig]] = None,
    deployment: Optional[TerminologyDeploymentConfig] = None,
    egress: Optional[KnowledgeEgressClient] = None,
) -> Dict[str, TerminologyKnowledgeConnector]:
    sources = fragments or load_terminology_source_fragments()
    deploy = deployment or load_deployment_config()
    client = TerminologyEgressClient(
        egress or KnowledgeEgressClient(all_allowed_hosts(sources)),
    )
    types = local_connector_types()
    built: Dict[str, TerminologyKnowledgeConnector] = {}
    for source_id, scfg in sources.items():
        if not source_is_operable(scfg, deployment=deploy):
            continue
        cls = types.get(source_id)
        if cls is None:
            continue
        built[source_id] = cls(cfg=scfg, egress=client)
    return built


_SYSTEM_TO_SOURCE = {
    "http://id.nlm.nih.gov/mesh": "mesh",
    "http://id.who.int/icd/entity": "icd11",
    "http://hl7.org/fhir/sid/icd-10-cm": "icd10cm",
    "http://loinc.org": "loinc",
    "http://www.nlm.nih.gov/research/umls": "umls",
    "http://purl.obolibrary.org/obo/hp": "hpo_terms",
}


def source_id_for_system(system: str) -> str:
    normalized = system.rstrip("/")
    if normalized in _SYSTEM_TO_SOURCE:
        return _SYSTEM_TO_SOURCE[normalized]
    from src.medical.terminology.systems import normalize_system

    uri = normalize_system(system).value
    return _SYSTEM_TO_SOURCE.get(uri, "")
