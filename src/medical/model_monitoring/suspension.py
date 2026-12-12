"""Process-wide route suspension checks used by the model gateway."""

from __future__ import annotations

from functools import lru_cache

from src.medical.model_monitoring.store import ModelMonitoringStore


@lru_cache(maxsize=1)
def get_model_monitoring_store() -> ModelMonitoringStore:
    return ModelMonitoringStore()


def clear_model_monitoring_store_cache() -> None:
    get_model_monitoring_store.cache_clear()  # type: ignore[attr-defined]


def is_route_suspended(model_id: str) -> bool:
    return get_model_monitoring_store().get_suspension(model_id).suspended
