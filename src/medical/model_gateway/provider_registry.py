"""In-memory provider registry — health and enablement for gateway admin views."""

from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Dict, List, Optional

from src.medical.config import load_model_routing_config


@dataclass
class ProviderHealthState:
    healthy: bool = True
    enabled: bool = True
    detail: str = "ok"


class MedxModelProviderRegistry:
    """Tracks operator-controlled enablement and runtime health (no external probes in Phase 1)."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._health: Dict[str, ProviderHealthState] = {}
        self._seed_from_config()

    def _seed_from_config(self) -> None:
        doc = load_model_routing_config()
        providers = doc.get("providers") or []
        if not isinstance(providers, list):
            return
        with self._lock:
            for row in providers:
                if not isinstance(row, dict):
                    continue
                pid = str(row.get("provider_id") or "").strip()
                if not pid:
                    continue
                self._health.setdefault(pid, ProviderHealthState())

    def set_health(self, provider_id: str, *, healthy: bool, detail: str = "") -> None:
        with self._lock:
            state = self._health.setdefault(provider_id, ProviderHealthState())
            state.healthy = healthy
            state.detail = detail or ("ok" if healthy else "unhealthy")

    def set_enabled(self, provider_id: str, enabled: bool) -> None:
        with self._lock:
            state = self._health.setdefault(provider_id, ProviderHealthState())
            state.enabled = enabled

    def health(self, provider_id: str) -> ProviderHealthState:
        with self._lock:
            return self._health.get(provider_id, ProviderHealthState(healthy=False, enabled=False, detail="unknown"))

    def list_provider_definitions(self) -> List[Dict[str, Any]]:
        doc = load_model_routing_config()
        providers = doc.get("providers") or []
        if not isinstance(providers, list):
            return []
        return [p for p in providers if isinstance(p, dict)]


_REGISTRY: Optional[MedxModelProviderRegistry] = None
_REGISTRY_LOCK = Lock()


def get_model_provider_registry() -> MedxModelProviderRegistry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            _REGISTRY = MedxModelProviderRegistry()
        return _REGISTRY


def clear_model_provider_registry() -> None:
    global _REGISTRY
    with _REGISTRY_LOCK:
        _REGISTRY = None