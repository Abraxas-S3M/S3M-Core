"""Connector registration for disease_knowledge — mirrors MX-47 @register_connector locally."""

from __future__ import annotations

from typing import Dict, Type

_REGISTRY: Dict[str, Type] = {}


def register_connector(cls: Type) -> Type:
    sid = getattr(cls, "source_id", None)
    if not sid:
        raise ValueError("connector missing source_id")
    _REGISTRY[str(sid)] = cls
    return cls


def registered_connectors() -> Dict[str, Type]:
    return dict(_REGISTRY)


def import_connectors() -> None:
    """Import connector modules for side-effect registration."""
    from src.medical.disease_knowledge.connectors import hpo, mondo, monarch, orphanet  # noqa: F401
