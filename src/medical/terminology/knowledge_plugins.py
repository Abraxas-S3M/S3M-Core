"""Bridge to MX-47 @register_connector when merged; local registry until then."""

from __future__ import annotations

from typing import Any, Callable, Dict, Type

_LOCAL_REGISTRY: Dict[str, Type[Any]] = {}


def register_connector(source_id: str) -> Callable[[Type[Any]], Type[Any]]:
    """Register a terminology knowledge connector (MX-47 compatible decorator)."""

    def _decorate(cls: Type[Any]) -> Type[Any]:
        _LOCAL_REGISTRY[source_id] = cls
        try:
            from src.medical.knowledge.plugins import register_connector as platform_register  # type: ignore

            return platform_register(source_id)(cls)
        except ImportError:
            return cls

    return _decorate


def local_connector_types() -> Dict[str, Type[Any]]:
    return dict(_LOCAL_REGISTRY)


def mx47_plugins_available() -> bool:
    try:
        import src.medical.knowledge.plugins  # noqa: F401

        return True
    except ImportError:
        return False
