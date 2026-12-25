"""Versioned active model registry entries (inference gated at fleet level)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

from src.acquisition.sovereign_nine.admission_states import AcquisitionAdmissionState
from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, load_catalog
from src.acquisition.sovereign_nine.vault_layout import (
    approved_version_prefix,
    quarantine_prefix_for,
    runtime_version_prefix,
)

_DEFAULT_ACTIVE = Path("configs/sovereign_nine/active_engine_integration.yaml")
_DEFAULT_ADMISSION = Path("configs/sovereign_nine/model_admission_registry.yaml")


@dataclass(frozen=True)
class ActiveModelRecord:
    model_id: str
    engine_id: str
    version_tag: str
    publisher: str
    upstream_repo: str
    checkpoint_revision: str
    precision: str
    cortex_council_role: str
    acquisition_state: AcquisitionAdmissionState
    integrity_status: str
    security_approval_status: str
    quarantine_prefix: str
    approved_prefix: str
    runtime_prefix: str
    gpu_profile_id: str
    inference_runtime: str
    runtime_approval: str
    license_verified: bool


@dataclass(frozen=True)
class ActiveIntegrationRegistry:
    version: int
    inference_activation_gate: bool
    preserve_quarantine_original: bool
    project_tigon_isolated: bool
    integration_priority: Tuple[str, ...]
    models: Tuple[ActiveModelRecord, ...]

    def model_by_id(self, model_id: str) -> Optional[ActiveModelRecord]:
        for row in self.models:
            if row.model_id == model_id:
                return row
        return None

    def engine_ids(self) -> List[str]:
        return [m.engine_id for m in self.models if m.engine_id]


def _parse_admission_state(raw: str) -> AcquisitionAdmissionState:
    try:
        return AcquisitionAdmissionState(str(raw).strip())
    except ValueError:
        return AcquisitionAdmissionState.READY_FOR_ACQUISITION


def load_active_registry(
    *,
    active_path: str | Path = _DEFAULT_ACTIVE,
    admission_path: str | Path = _DEFAULT_ADMISSION,
    catalog_path: str | Path = "configs/sovereign_nine/acquisition_catalog.yaml",
    version_tag: str = "v1",
) -> ActiveIntegrationRegistry:
    """Merge active integration YAML with admission registry and catalog vault paths."""
    active_doc = yaml.safe_load(Path(active_path).read_text(encoding="utf-8")) or {}
    root = active_doc.get("sovereign_nine_active_integration") or {}
    if not isinstance(root, dict):
        raise ValueError("invalid sovereign_nine_active_integration root")

    admission_doc = yaml.safe_load(Path(admission_path).read_text(encoding="utf-8")) or {}
    admission_root = admission_doc.get("sovereign_nine_model_registry") or {}
    admission_models: Mapping[str, Any] = {
        str(row.get("model_id")): row
        for row in (admission_root.get("models") or [])
        if isinstance(row, dict) and row.get("model_id")
    }

    catalog: SovereignNineCatalog = load_catalog(catalog_path)
    catalog_by_id = {m.model_id: m for m in catalog.models}

    overrides: Dict[str, Dict[str, Any]] = {}
    for row in root.get("models") or []:
        if isinstance(row, dict) and row.get("model_id"):
            overrides[str(row["model_id"])] = row

    priority = tuple(str(x) for x in (root.get("integration_priority") or []))
    records: List[ActiveModelRecord] = []

    model_ids = sorted(catalog_by_id.keys(), key=lambda mid: (priority.index(mid) if mid in priority else 99, mid))
    for model_id in model_ids:
        entry = catalog_by_id[model_id]
        adm = admission_models.get(model_id) or {}
        ov = overrides.get(model_id) or {}
        engine_id = str(ov.get("engine_id") or adm.get("engine_id") or "").strip()
        gpu_profile_id = str(ov.get("gpu_profile_id") or adm.get("gpu_profile_id") or model_id).strip()
        ver = str(ov.get("version_tag") or root.get("default_version_tag") or version_tag).strip()
        records.append(
            ActiveModelRecord(
                model_id=model_id,
                engine_id=engine_id,
                version_tag=ver,
                publisher=str(adm.get("publisher") or entry.publisher).strip(),
                upstream_repo=str(adm.get("upstream_repo") or entry.upstream_repo).strip(),
                checkpoint_revision=str(
                    adm.get("checkpoint_revision") or entry.pinned_source_revision or ""
                ).strip(),
                precision=str(adm.get("precision") or entry.native_precision).strip(),
                cortex_council_role=str(adm.get("cortex_council_role") or "").strip(),
                acquisition_state=_parse_admission_state(
                    str(ov.get("admission_state") or adm.get("admission_state") or "READY_FOR_ACQUISITION")
                ),
                integrity_status=str(adm.get("integrity_status") or "not_verified").strip(),
                security_approval_status=str(adm.get("security_approval_status") or "quarantine").strip(),
                quarantine_prefix=quarantine_prefix_for(entry),
                approved_prefix=approved_version_prefix(catalog, entry, ver),
                runtime_prefix=runtime_version_prefix(catalog, entry, ver),
                gpu_profile_id=gpu_profile_id,
                inference_runtime=str(
                    ov.get("inference_runtime") or adm.get("required_runtime") or "unassigned"
                ).strip(),
                runtime_approval=str(ov.get("runtime_approval") or "pending_operator_verification").strip(),
                license_verified=bool(ov.get("license_verified", False)),
            )
        )

    return ActiveIntegrationRegistry(
        version=int(root.get("version") or 1),
        inference_activation_gate=bool(root.get("inference_activation_gate", True)),
        preserve_quarantine_original=bool(root.get("preserve_quarantine_original", True)),
        project_tigon_isolated=bool(root.get("project_tigon_isolated", True)),
        integration_priority=priority,
        models=tuple(records),
    )