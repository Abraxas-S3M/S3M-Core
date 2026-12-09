"""Acquisition preflight — license gates, pinned revisions, credential checks; no downloads."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.config import load_sources_catalog, load_storage_layout
from src.medical.constants import ALL_PIPELINE_PREFIXES
from src.medical.registry import MedxModelRegistry, load_model_manifest


@dataclass
class PreflightCheck:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass
class PreflightReport:
    generated_at: str
    stage: str
    checks: List[PreflightCheck] = field(default_factory=list)
    models: List[Dict[str, Any]] = field(default_factory=list)
    source_repos: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def ready_for_transfer(self) -> bool:
        return all(c.passed for c in self.checks)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "stage": self.stage,
            "ready_for_transfer": self.ready_for_transfer,
            "checks": [c.to_dict() for c in self.checks],
            "models": self.models,
            "source_repos": self.source_repos,
        }


def _check_storage_prefixes() -> PreflightCheck:
    layout = load_storage_layout()
    prefixes = layout.get("prefixes") or {}
    expected = {p.rstrip("/") + "/" for p in ALL_PIPELINE_PREFIXES}
    configured = {str(v) for v in prefixes.values() if v}
    missing = expected - configured
    if missing:
        return PreflightCheck(
            name="storage_prefixes",
            passed=False,
            detail=f"missing configured prefixes: {sorted(missing)}",
        )
    return PreflightCheck(name="storage_prefixes", passed=True, detail="all pipeline prefixes defined")


def _check_r2_env() -> PreflightCheck:
    required = ("R2_ENDPOINT", "R2_ACCESS_KEY", "R2_SECRET_KEY", "R2_BUCKET")
    missing = [k for k in required if not (os.environ.get(k) or "").strip()]
    if missing:
        return PreflightCheck(
            name="r2_credentials",
            passed=False,
            detail=f"missing env (preflight catalog OK offline): {missing}",
        )
    return PreflightCheck(name="r2_credentials", passed=True, detail="R2 env present")


def _check_hf_token_for_gated() -> PreflightCheck:
    catalog = load_sources_catalog()
    gated = [m for m in catalog.get("models") or [] if isinstance(m, dict) and m.get("gated_access")]
    token = (os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN") or "").strip()
    if gated and not token:
        return PreflightCheck(
            name="hf_gated_token",
            passed=False,
            detail="gated models cataloged; HF token required before weight transfer (not in git)",
        )
    if gated:
        return PreflightCheck(name="hf_gated_token", passed=True, detail="HF token present for gated models")
    return PreflightCheck(name="hf_gated_token", passed=True, detail="no gated models or token configured")


def _check_disk_headroom_gb(min_gb: float = 100.0) -> PreflightCheck:
    usage = shutil.disk_usage(Path.cwd())
    free_gb = usage.free / (1024**3)
    if free_gb < min_gb:
        return PreflightCheck(
            name="disk_headroom",
            passed=False,
            detail=f"free disk {free_gb:.1f} GB below minimum {min_gb} GB for staging",
        )
    return PreflightCheck(name="disk_headroom", passed=True, detail=f"free disk {free_gb:.1f} GB")


def _check_model_pins(registry: MedxModelRegistry) -> List[PreflightCheck]:
    checks: List[PreflightCheck] = []
    for entry in registry.entries:
        if entry.existing_r2_prefix:
            checks.append(
                PreflightCheck(
                    name=f"model_{entry.model_id}_reference",
                    passed=True,
                    detail=f"references existing quarantine at {entry.existing_r2_prefix}",
                )
            )
            continue
        if entry.gated_access and entry.status == "not_acquired":
            manifest = load_model_manifest(entry.manifest_path) if entry.manifest_path else {}
            rev_ok = bool(manifest.get("variants") and any(
                isinstance(v, dict) and str(v.get("source_revision") or "").strip()
                for v in manifest.get("variants") or []
            ))
            checks.append(
                PreflightCheck(
                    name=f"model_{entry.model_id}_license_gate",
                    passed=not entry.inference_enabled,
                    detail="gated — license acceptance required before download",
                )
            )
            checks.append(
                PreflightCheck(
                    name=f"model_{entry.model_id}_revision_pin",
                    passed=rev_ok or entry.status != "not_acquired",
                    detail="source_revision must be pinned in manifest before transfer",
                )
            )
    return checks


def run_acquisition_preflight(
    *,
    registry: Optional[MedxModelRegistry] = None,
    skip_r2: bool = False,
) -> PreflightReport:
    reg = registry or MedxModelRegistry.from_config()
    checks = [_check_storage_prefixes(), _check_disk_headroom_gb()]
    if not skip_r2:
        checks.append(_check_r2_env())
    checks.append(_check_hf_token_for_gated())
    checks.extend(_check_model_pins(reg))
    catalog = load_sources_catalog()
    return PreflightReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        stage=str(catalog.get("stage") or "catalog_only"),
        checks=checks,
        models=[e.to_dict() for e in reg.entries],
        source_repos=[a.to_dict() for a in reg.source_adapters],
    )