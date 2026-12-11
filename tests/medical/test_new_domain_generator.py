"""Generator smoke test — throwaway domain in a temp tree with router discovery."""

from __future__ import annotations

from pathlib import Path

from scripts.medical.new_domain import scaffold


def test_scaffold_writes_router_export(tmp_path: Path) -> None:
    domain = "mx03_throwaway"
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "api").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "api" / "__init__.py").write_text("", encoding="utf-8")
    scaffold(domain, repo_root=tmp_path)
    routes = tmp_path / "src" / "api" / f"medical_{domain}_routes.py"
    assert "router = " in routes.read_text(encoding="utf-8")


def test_throwaway_routes_file_matches_discovery_glob(tmp_path: Path) -> None:
    domain = "mx03_throwaway"
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "api").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "api" / "__init__.py").write_text("", encoding="utf-8")
    scaffold(domain, repo_root=tmp_path)
    matches = list((tmp_path / "src" / "api").glob("medical_*_routes.py"))
    assert any(p.stem == f"medical_{domain}_routes" for p in matches)


def test_mx03_registry_discovers_system_routes() -> None:
    from src.api.medical_router_registry import discover_medical_routers

    modules = {item.module for item in discover_medical_routers() if item.ok}
    assert "medical_system_routes" in modules
