"""Wire Sovereign Nine candidates into S3M orchestrator and Cortex defensive roles."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from src.integrations.sovereign_nine.routing import resolve_all_routes


@dataclass(frozen=True)
class OrchestratorSovereignPlan:
    routes: List[Dict[str, object]]
    any_routable: bool

    def summary(self) -> str:
        routable = sum(1 for r in self.routes if r.get("sovereign_nine"))
        return f"sovereign_routes={len(self.routes)} routable={routable}"


def build_orchestrator_sovereign_plan(
    *,
    routing_path: str = "configs/sovereign_nine/cortex_routing_map.yaml",
    engines_path: str = "configs/engines.yaml",
) -> OrchestratorSovereignPlan:
    """Read-only plan for mission integrators; does not load GPU weights."""
    routes = resolve_all_routes(routing_path=routing_path, engines_path=engines_path)
    records = [r.audit_record() for r in routes]
    return OrchestratorSovereignPlan(
        routes=records,
        any_routable=any(r.routable for r in routes),
    )