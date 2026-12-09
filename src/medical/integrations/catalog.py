"""Register Phase 2 integration interfaces keyed to medx_sources + audit catalog."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from src.medical.config import list_source_repos, list_upstream_audits
from src.medical.integrations.base import MedxIntegrationInterface, YamlAuditIntegration

_INTEGRATION_SPECS: List[Dict[str, Any]] = [
    {"integration_id": "ohif", "display_name": "OHIF DICOM Viewer", "category": "imaging_viewer", "upstream_name": "ohif"},
    {"integration_id": "monai", "display_name": "MONAI Imaging ML", "category": "imaging_analysis", "upstream_name": "monai"},
    {"integration_id": "cbioportal", "display_name": "cBioPortal Genomics", "category": "oncology_genomics", "upstream_name": "cbioportal"},
    {
        "integration_id": "synthetic_curated_germline_panel",
        "display_name": "SYNTHETIC Curated Germline Panel",
        "category": "genomics_evidence_foundation",
        "upstream_name": "synthetic-curated-germline-panel",
    },
    {"integration_id": "civic_v2", "display_name": "CIViC Molecular Evidence", "category": "molecular_evidence", "upstream_name": "civic_v2"},
    {"integration_id": "atlas3", "display_name": "OHDSI Atlas Cohorts", "category": "clinical_research", "upstream_name": "atlas3"},
    {"integration_id": "pyhealth", "display_name": "PyHealth Predictive ML", "category": "predictive_analytics", "upstream_name": "pyhealth"},
    {"integration_id": "scgpt", "display_name": "scGPT Single-Cell", "category": "experimental_molecular", "upstream_name": "scgpt", "experimental": True},
    {"integration_id": "boltz", "display_name": "Boltz Structure", "category": "experimental_molecular", "upstream_name": "boltz", "experimental": True},
]


def _index_by_name(rows: List[Mapping[str, Any]]) -> Dict[str, Mapping[str, Any]]:
    out: Dict[str, Mapping[str, Any]] = {}
    for row in rows:
        name = str(row.get("name") or "")
        if name:
            out[name] = row
    return out


def get_integration_registry() -> List[MedxIntegrationInterface]:
    sources = _index_by_name(list_source_repos())
    audits = _index_by_name(list_upstream_audits())
    registry: List[MedxIntegrationInterface] = []
    for spec in _INTEGRATION_SPECS:
        uname = str(spec["upstream_name"])
        registry.append(
            YamlAuditIntegration(
                integration_id=str(spec["integration_id"]),
                display_name=str(spec["display_name"]),
                category=str(spec["category"]),
                source_row=sources.get(uname) or {"name": uname},
                audit_row=audits.get(uname) or {},
                experimental=bool(spec.get("experimental")),
            )
        )
    return registry


def imaging_integration_contracts() -> Dict[str, Any]:
    """OHIF and MONAI staging contracts for multimodal review — no live execution."""
    out: Dict[str, Any] = {}
    for iface in get_integration_registry():
        c = iface.contract()
        if c.category in {"imaging_viewer", "imaging_analysis"}:
            out[c.integration_id] = c.to_dict()
    return out


def integration_snapshot(*, patient_id: str = "synthetic-unknown") -> Dict[str, Any]:
    integrations: Dict[str, Any] = {}
  # Mission: operators see staged adapters before any sandbox wire-up.
    probes: List[Dict[str, Any]] = []
    for iface in get_integration_registry():
        c = iface.contract()
        integrations[c.integration_id] = c.to_dict()
        probes.append(iface.synthetic_probe(patient_id=patient_id))
    return {
        "auto_execute_any": False,
        "integrations": integrations,
        "synthetic_probes": probes,
    }