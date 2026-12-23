"""Le Chonk R2 inventory reconciliation (metadata-only)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.integrations.lechonk.r2_acquisition import build_production_inventory_report


def reconcile_le_chonk_r2(
    *,
    manifest_path: str = "configs/model_manifests/mistral_large_4.yaml",
    lister: Any,
) -> Dict[str, Any]:
    """Return production inventory report for mistral-le-chonk quarantine prefixes."""
    return build_production_inventory_report(manifest_path, lister=lister)


def lechonk_skip_download_reason(report: Dict[str, Any]) -> List[str]:
    """If both FP8 and NVFP4 variants are admitted, skip re-downloading Le Chonk shards."""
    variants = report.get("variants") or []
    admitted = [v for v in variants if isinstance(v, dict) and v.get("admitted")]
    if len(admitted) >= 2 and report.get("admitted"):
        return ["le_chonk_complete_on_r2:skip_duplicate_weight_download"]
    reasons: List[str] = []
    for variant in variants:
        if not isinstance(variant, dict):
            continue
        if not variant.get("admitted"):
            tag = variant.get("variant_tag")
            reasons.append(f"le_chonk_incomplete:{tag}:{variant.get('reasons')}")
    return reasons