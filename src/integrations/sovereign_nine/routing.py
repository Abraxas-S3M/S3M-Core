"""Specialized Sovereign Nine routing for S3M apps and Cortex defensive agents."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from src.cortex.model_admission import ModelAdmissionGate, is_engine_routable
from src.integrations.sovereign_nine.flags import sovereign_nine_routing_enabled

_DEFAULT_ROUTING = Path("configs/sovereign_nine/cortex_routing_map.yaml")


@dataclass(frozen=True)
class SovereignNineRoute:
    logical_role: str
    backing_engine_id: str
    surface: str
    routable: bool
    fallback_engine_id: str
    denial_reason: str

    def audit_record(self) -> Dict[str, Any]:
        return {
            "logical_role": self.logical_role,
            "backing_engine": self.backing_engine_id,
            "surface": self.surface,
            "sovereign_nine": self.routable,
            "fallback_engine": self.fallback_engine_id,
            "denial_reason": self.denial_reason,
        }


def _load_routing_doc(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def resolve_sovereign_route(
    *,
    surface: str,
    logical_role: str,
    routing_path: str | Path = _DEFAULT_ROUTING,
    engines_path: str = "configs/engines.yaml",
    gate: Optional[ModelAdmissionGate] = None,
    fallback_engine_id: str = "",
) -> SovereignNineRoute:
    """
    Resolve sovereign backing engine for a logical role.

    Inference remains off unless env + fleet gates enable routing; admission must pass.
    """
    doc = _load_routing_doc(Path(routing_path))
    root = doc.get("sovereign_nine_routing") or {}
    surface_map = root.get(surface) or {}
    if not isinstance(surface_map, dict):
        surface_map = {}

    configured = str(surface_map.get(logical_role) or "").strip()
    rollback = str(root.get("rollback_engine_id") or fallback_engine_id or "mistral").strip()

    if not sovereign_nine_routing_enabled():
        return SovereignNineRoute(
            logical_role=logical_role,
            backing_engine_id=rollback,
            surface=surface,
            routable=False,
            fallback_engine_id=rollback,
            denial_reason="sovereign_nine_routing_disabled",
        )

    if not configured:
        return SovereignNineRoute(
            logical_role=logical_role,
            backing_engine_id=rollback,
            surface=surface,
            routable=False,
            fallback_engine_id=rollback,
            denial_reason="no_sovereign_binding",
        )

    if not is_engine_routable(configured, engines_path):
        return SovereignNineRoute(
            logical_role=logical_role,
            backing_engine_id=rollback,
            surface=surface,
            routable=False,
            fallback_engine_id=rollback,
            denial_reason="engine_not_routable",
        )

    gate = gate or ModelAdmissionGate(engines_path=engines_path)
    decision = gate.evaluate(configured, production=True)
    if not decision.allowed:
        return SovereignNineRoute(
            logical_role=logical_role,
            backing_engine_id=rollback,
            surface=surface,
            routable=False,
            fallback_engine_id=rollback,
            denial_reason="admission_denied:" + ";".join(decision.reasons[:3]),
        )

    return SovereignNineRoute(
        logical_role=logical_role,
        backing_engine_id=configured,
        surface=surface,
        routable=True,
        fallback_engine_id=rollback,
        denial_reason="",
    )


def resolve_all_routes(
    *,
    routing_path: str | Path = _DEFAULT_ROUTING,
    engines_path: str = "configs/engines.yaml",
) -> List[SovereignNineRoute]:
    doc = _load_routing_doc(Path(routing_path))
    root = doc.get("sovereign_nine_routing") or {}
    routes: List[SovereignNineRoute] = []
    for surface in ("s3m_applications", "cortex_defensive_agents"):
        surface_map = root.get(surface) or {}
        if not isinstance(surface_map, dict):
            continue
        for role in surface_map:
            routes.append(
                resolve_sovereign_route(
                    surface=surface,
                    logical_role=str(role),
                    routing_path=routing_path,
                    engines_path=engines_path,
                )
            )
    return routes