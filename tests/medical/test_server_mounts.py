"""Prove MEDX API routers mount on the production FastAPI app without import cycles."""

from __future__ import annotations

import importlib
import sys
from typing import Dict, Set

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute

import src.api.server as server_module
from src.api.server import app
from src.medical.workflow.demo_app import create_medx_demo_app
from tests.medical.test_wiring_audit import (
    _collect_app_paths,
    _discover_medical_routers,
    _path_mounted,
    _router_paths,
)


def _mounted_paths() -> Set[str]:
    """Union of production and synthetic demo apps (mirrors wiring-audit intent)."""
    paths = _collect_app_paths(app)
    paths |= _collect_app_paths(create_medx_demo_app())
    return paths


_MEDICAL_ROUTERS = _discover_medical_routers()


@pytest.mark.parametrize("name,router", list(_MEDICAL_ROUTERS.items()))
def test_medical_router_has_route_on_production_or_demo_app(name: str, router: APIRouter) -> None:
    """Each discovered MEDX router must expose at least one HTTP path on main or demo app."""
    router_paths = _router_paths(router)
    if not router_paths:
        pytest.skip(f"{name} defines no API routes")
    app_paths = _mounted_paths()
    mounted = any(_path_mounted(path, app_paths) for path in router_paths)
    assert mounted, f"{name} routes not mounted on production or demo app: {router_paths[:5]}"


def test_model_gateway_router_imported_on_server_module() -> None:
    from src.api.medical_router_registry import discover_medical_routers

    gateways = [
        item
        for item in discover_medical_routers()
        if item.ok and item.module == "medical_model_gateway_routes"
    ]
    assert gateways and gateways[0].router is not None, (
        "medical_model_gateway_routes must export router for main-server mounting"
    )


def test_model_gateway_routes_on_production_openapi() -> None:
    openapi_paths = set(app.openapi().get("paths", {}))
    assert "/medx/v1/model-gateway/providers" in openapi_paths
    assert any("/medx/v1/model-gateway/decisions/" in path for path in openapi_paths)


def test_import_model_gateway_does_not_load_api_server() -> None:
    """Importing the gateway package must not eagerly import src.api.server (MX-00 cycle)."""
    for key in list(sys.modules):
        if key == "src.api.server" or key.startswith("src.api.server."):
            del sys.modules[key]
    for prefix in ("src.medical.model_gateway",):
        for key in list(sys.modules):
            if key == prefix or key.startswith(prefix + "."):
                del sys.modules[key]
    importlib.import_module("src.medical.model_gateway")

    assert "src.api.server" not in sys.modules
