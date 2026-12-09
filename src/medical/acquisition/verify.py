"""Wrap shared R2 acquisition verifier for MEDX manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from src.integrations.lechonk.r2_acquisition import (
    ObjectLister,
    build_production_inventory_report,
)


def build_medx_inventory_report(
    manifest_path: str,
    *,
    lister: ObjectLister,
    inventory_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    report = build_production_inventory_report(
        manifest_path,
        lister=lister,
        inventory_dir=inventory_dir,
    )
    report["domain"] = "medx"
    report["manifest_path"] = manifest_path
    return report