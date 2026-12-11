"""Integrative Engine hook (MX-19) — product quality for manufactured routes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Protocol, Sequence


@dataclass(frozen=True)
class IntegrativeRouteCandidate:
    route_id: str
    label: str
    domain: str
    role: str
    product_quality_verified: Optional[bool] = None


class IntegrativeRouteSource(Protocol):
    def list_candidates(self, patient_id: str) -> List[IntegrativeRouteCandidate]:
        ...


class StubIntegrativeRouteSource:
    """Placeholder until MX-19 integrative engine lands on main."""

    def list_candidates(self, patient_id: str) -> List[IntegrativeRouteCandidate]:
        _ = patient_id
        return []


def resolve_product_quality(
    route_id: str,
    candidates: Sequence[IntegrativeRouteCandidate],
) -> Optional[bool]:
    for c in candidates:
        if c.route_id == route_id:
            return c.product_quality_verified
    return None
