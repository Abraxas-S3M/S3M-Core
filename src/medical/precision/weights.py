"""Load governance-approved precision scoring weights per tenant."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Mapping

import yaml

_WEIGHTS_PATH = Path("configs/medical/precision_weights.yaml")


@dataclass(frozen=True)
class PrecisionWeightsRecord:
    tenant_id: str
    version: str
    approver: str
    effective_date: str
    weights: Dict[str, float]


def _validate_weights(weights: Mapping[str, float]) -> Dict[str, float]:
    required = {"evidence", "safety", "fit", "benefit", "feasibility"}
    missing = required - set(weights.keys())
    if missing:
        raise ValueError(f"precision weights missing keys: {sorted(missing)}")
    w = {k: float(weights[k]) for k in required}
    total = sum(w.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError("precision weights must sum to 1.0")
    return w


def load_precision_weights(
    *,
    tenant_id: str | None = None,
    path: Path | None = None,
) -> PrecisionWeightsRecord:
    """Mission control: only approved weight tables may alter route ranking."""
    config_path = path or _WEIGHTS_PATH
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    default_tenant = str(raw.get("default_tenant") or "default")
    tid = tenant_id or default_tenant
    tenants = raw.get("tenants") or {}
    if tid not in tenants:
        raise KeyError(f"unknown precision weights tenant: {tid}")
    row = tenants[tid]
    return PrecisionWeightsRecord(
        tenant_id=tid,
        version=str(row["version"]),
        approver=str(row["approver"]),
        effective_date=str(row["effective_date"]),
        weights=_validate_weights(row["weights"]),
    )
