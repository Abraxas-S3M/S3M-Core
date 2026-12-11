"""MEDX API router auto-discovery and single-call mounting (MX-03)."""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute

LOGGER = logging.getLogger(__name__)

_API_DIR = Path(__file__).resolve().parent

# Routers included directly on the main API server (leaf modules use nested includes elsewhere).
_MAIN_SERVER_MODULES = frozenset(
    {
        "medical_crypto_routes",
        "medical_cds_hooks_routes",
        "medical_knowledge_routes",
        "medical_interactions_routes",
        "medical_model_gateway_routes",
        "medical_system_routes",
        "medical_literature_routes",
    }
)


# Routers whose prefix is absolute under this namespace are mounted on the main app automatically,
# so a new domain (scripts/medical/new_domain.py uses prefix "/api/medical/<name>") needs no edit to
# this file, src/api/medical_routes.py or src/api/server.py. Never nest such a router under
# `medical_router` (prefix /api/medx): that produces doubled paths like /api/medx/api/medical/...
AUTO_MOUNT_PREFIX = "/api/medical/"


@dataclass(frozen=True)
class MedicalRouterDiscovery:
    """One discovered `medical_*_routes.py` module and its exported router."""

    module: str
    router: Optional[APIRouter]
    import_error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.import_error is None and self.router is not None


def is_main_server_router(item: "MedicalRouterDiscovery") -> bool:
    """True when the router is mounted directly on the main API app."""
    if item.module in _MAIN_SERVER_MODULES:
        return True
    prefix = getattr(item.router, "prefix", "") or ""
    return prefix.startswith(AUTO_MOUNT_PREFIX)


def discover_medical_routers() -> List[MedicalRouterDiscovery]:
    """Import every `medical_*_routes.py` and read its `router` export."""
    discoveries: List[MedicalRouterDiscovery] = []
    for path in sorted(_API_DIR.glob("medical_*_routes.py")):
        module_stem = path.stem
        module_name = f"src.api.{module_stem}"
        try:
            mod = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001 — record for admin router report
            LOGGER.warning("MEDX router import failed for %s: %s", module_name, exc)
            discoveries.append(MedicalRouterDiscovery(module=module_stem, router=None, import_error=str(exc)))
            continue
        router = getattr(mod, "router", None)
        if not isinstance(router, APIRouter):
            discoveries.append(
                MedicalRouterDiscovery(
                    module=module_stem,
                    router=None,
                    import_error="module does not export APIRouter `router`",
                )
            )
            continue
        discoveries.append(MedicalRouterDiscovery(module=module_stem, router=router))
    return discoveries


def list_router_import_failures() -> Dict[str, str]:
    """Module stems with import or convention failures (for GET /system/routers)."""
    return {
        item.module: item.import_error or "unknown failure"
        for item in discover_medical_routers()
        if not item.ok
    }


def iter_http_paths(router: APIRouter) -> Set[str]:
    paths: Set[str] = set()
    for route in router.routes:
        if isinstance(route, APIRoute):
            paths.add(route.path)
        elif isinstance(route, APIRouter):
            paths |= iter_http_paths(route)
        else:
            child = getattr(route, "routes", None)
            if child:
                nested = APIRouter()
                nested.routes = list(child)
                paths |= iter_http_paths(nested)
    return paths


def mount_medical_routers(app: FastAPI) -> None:
    """Mount MEDX healthcare routers on the main API app with one call."""
    import sys

    from src.api.medical_model_gateway_routes import model_gateway_router
    from src.api.medical_routes import medical_router

    server_module = sys.modules.get("src.api.server")
    if server_module is not None:
        setattr(server_module, "model_gateway_router", model_gateway_router)
    server_mod = sys.modules.get("src.api.server")
    if server_mod is not None:
        server_mod.model_gateway_router = model_gateway_router

    app.include_router(medical_router, tags=["MEDX Healthcare"])
    for item in discover_medical_routers():
        if not item.ok or not is_main_server_router(item):
            continue
        assert item.router is not None
        tags = list(item.router.tags or [])
        app.include_router(item.router, tags=tags or ["MEDX"])
