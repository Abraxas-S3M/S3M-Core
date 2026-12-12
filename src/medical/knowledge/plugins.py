"""MX-47 plugin registry — register connectors without editing connectors_impl.py."""

from __future__ import annotations

from typing import Callable, Dict, Optional, Type

from src.medical.knowledge.connector import KnowledgeConnector

ConnectorFactory = Callable[..., KnowledgeConnector]

_REGISTRY: Dict[str, Type[KnowledgeConnector]] = {}


def register_connector(source_id: str) -> Callable[[Type[KnowledgeConnector]], Type[KnowledgeConnector]]:
    """Decorator: map ``source_id`` to a connector class discovered at import time."""

    def _wrap(cls: Type[KnowledgeConnector]) -> Type[KnowledgeConnector]:
        sid = source_id.strip().lower()
        if sid in _REGISTRY and _REGISTRY[sid] is not cls:
            raise ValueError(f"duplicate knowledge connector registration for {sid!r}")
        _REGISTRY[sid] = cls
        cls.source_id = sid  # type: ignore[attr-defined]
        return cls

    return _wrap


def connector_class_for(source_id: str) -> Optional[Type[KnowledgeConnector]]:
    return _REGISTRY.get(source_id.strip().lower())


def registered_connector_ids() -> frozenset[str]:
    return frozenset(_REGISTRY.keys())


def reset_connector_registry_for_tests() -> None:
    """Test isolation only — clears plugin registrations."""
    _REGISTRY.clear()
