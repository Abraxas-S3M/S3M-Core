"""Federated aggregate run records — site-scoped non-identifying counts (Prompt 27)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class FederatedAggregateCell:
    aggregate_id: str
    version: str
    site_id: str
    tenant_id: str
    checkpoint_id: str
    digest: str
    counts: Dict[str, int]
    superseded_by_version: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "aggregate_id": self.aggregate_id,
            "version": self.version,
            "site_id": self.site_id,
            "tenant_id": self.tenant_id,
            "checkpoint_id": self.checkpoint_id,
            "digest": self.digest,
            "counts": self.counts,
            "superseded_by_version": self.superseded_by_version,
            "non_identifying_aggregate": True,
        }


def aggregate_digest(counts: Dict[str, int]) -> str:
    payload = json.dumps(counts, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def demo_aggregate_catalog(*, tenant_id: str) -> List[FederatedAggregateCell]:
    """Synthetic site cells for forecast-performance and completeness workflows."""
    base_id = "agg-synth-forecast-demo"
    cells: List[FederatedAggregateCell] = []
    specs = [
        ("site-alpha", "v1", {"forecast_eligible": 120, "outcome_observed": 88, "follow_up_incomplete": 12}),
        ("site-beta", "v1", {"forecast_eligible": 95, "outcome_observed": 70, "follow_up_incomplete": 8}),
        ("site-gamma", "v1", {"forecast_eligible": 60, "outcome_observed": 41, "follow_up_incomplete": 6}),
    ]
    for site_id, version, counts in specs:
        cells.append(
            FederatedAggregateCell(
                aggregate_id=base_id,
                version=version,
                site_id=site_id,
                tenant_id=tenant_id,
                checkpoint_id=f"chk-{site_id}-{version}",
                digest=aggregate_digest(counts),
                counts=counts,
            )
        )
    corrected = dict(specs[0][2])
    corrected["outcome_observed"] = 91
    corrected["follow_up_incomplete"] = 9
    cells.append(
        FederatedAggregateCell(
            aggregate_id=base_id,
            version="v1-corrected-alpha",
            site_id="site-alpha",
            tenant_id=tenant_id,
            checkpoint_id="chk-site-alpha-v1-corrected",
            digest=aggregate_digest(corrected),
            counts=corrected,
            superseded_by_version=None,
        )
    )
    mark_superseded = [c for c in cells if c.site_id == "site-alpha" and c.version == "v1"]
    if mark_superseded:
        orig = mark_superseded[0]
        cells[cells.index(orig)] = FederatedAggregateCell(
            aggregate_id=orig.aggregate_id,
            version=orig.version,
            site_id=orig.site_id,
            tenant_id=orig.tenant_id,
            checkpoint_id=orig.checkpoint_id,
            digest=orig.digest,
            counts=orig.counts,
            superseded_by_version="v1-corrected-alpha",
        )
    return cells


def resolve_aggregate(
    catalog: List[FederatedAggregateCell],
    *,
    aggregate_id: str,
    version: str,
    site_id: str,
) -> Optional[FederatedAggregateCell]:
    for cell in catalog:
        if cell.aggregate_id == aggregate_id and cell.version == version and cell.site_id == site_id:
            return cell
    return None