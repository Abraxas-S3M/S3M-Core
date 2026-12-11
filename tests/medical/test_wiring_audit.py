"""MEDX component wiring audit — routers, static surfaces, config producers, engine manifests."""

from __future__ import annotations

import importlib
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Set, Tuple

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from starlette.routing import Mount, Route

from src.medical.config import load_engines_config, load_task_router_config
from src.medical.task_router.producers import (
    DISPATCHABLE_DETERMINISTIC_TASK_IDS,
    dispatch_deterministic_producer,
)
from src.medical.task_router.registry import MedxProducerRegistry
from src.medical.workflow.demo_app import create_medx_demo_app

_REPO = Path(__file__).resolve().parents[2]
_STATIC_ROOT = _REPO / "src" / "medical" / "workflow" / "static"
_API_GLOB = "src/api/medical_*.py"

_HREF_RE = re.compile(
    r"""(?:href|src)\s*=\s*["']([^"']+)["']|fetch\s*\(\s*["']([^"']+)["']""",
    re.IGNORECASE,
)

def _norm_path(path: str) -> str:
    collapsed = path.rstrip("/") or "/"
    return re.sub(r"\{[^}]+\}", "{}", collapsed)


def _collect_app_paths(app) -> Set[str]:
    """HTTP paths from OpenAPI (avoids double-prefix bugs on nested include_router)."""
    paths: Set[str] = set()
    try:
        # Medical routers mount late during `server` import; drop cached schema so paths match.
        if getattr(app, "openapi_schema", None) is not None:
            app.openapi_schema = None
        for path in app.openapi().get("paths", {}):
            paths.add(_norm_path(path))
    except Exception:  # noqa: BLE001
        pass
    for route in app.routes:
        if isinstance(route, Mount):
            paths.add(_norm_path(route.path))
    return paths


def _discover_medical_routers() -> Dict[str, APIRouter]:
    """Discover routers via MX-03 registry (`router` export on medical_*_routes.py)."""
    from src.api.medical_router_registry import discover_medical_routers

    routers: Dict[str, APIRouter] = {}
    for item in discover_medical_routers():
        if item.ok and item.router is not None:
            routers[item.module] = item.router
    return routers


def _router_paths(router: APIRouter) -> List[str]:
    out: List[str] = []
    for route in router.routes:
        if isinstance(route, APIRoute):
            out.append(_norm_path(route.path))
    return out


def _path_mounted(suffix: str, app_paths: Set[str]) -> bool:
    if suffix in app_paths:
        return True
    if not suffix.startswith("/"):
        suffix = "/" + suffix
    return any(p.endswith(suffix) or suffix.endswith(p) for p in app_paths)


def _demo_static_mounts() -> Dict[str, Path]:
    """Mount prefixes used by create_medx_demo_app for static HTML surfaces."""
    return {
        "/medx-demo": _STATIC_ROOT,
        "/medx-patient-demo": _STATIC_ROOT / "patient",
        "/medx-hospital-ehr": _STATIC_ROOT / "hospital" / "ehr",
        "/medx-hospital-workbench": _STATIC_ROOT / "hospital" / "workbench",
        "/medx-operator-demo": _STATIC_ROOT / "operator",
    }


def _html_demo_url(rel: Path) -> str:
    if rel.parts[0] == "hospital":
        sub = rel.parts[1]
        rest = Path(*rel.parts[2:])
        base = "/medx-hospital-ehr" if sub == "ehr" else "/medx-hospital-workbench"
        if not rest.parts or (rest.name == "index.html" and len(rest.parts) == 1):
            return f"{base}/"
        if rest.name == "index.html":
            return f"{base}/{rest.parent.as_posix()}/"
        return f"{base}/{rest.as_posix()}"
    if rel.parts[0] == "patient":
        return "/medx-patient-demo/" if rel.name == "index.html" else f"/medx-patient-demo/{rel.name}"
    if rel.parts[0] == "operator":
        return "/medx-operator-demo/" if rel.name == "index.html" else f"/medx-operator-demo/{rel.name}"
    return "/medx-demo/" if rel.name == "index.html" else f"/medx-demo/{rel.as_posix()}"


def _url_to_static_file(url_path: str, mounts: Dict[str, Path]) -> Path | None:
    for mount, root in sorted(mounts.items(), key=lambda item: -len(item[0])):
        prefix = mount.rstrip("/")
        if url_path != prefix and not url_path.startswith(prefix + "/"):
            continue
        suffix = url_path[len(prefix) :].lstrip("/")
        if not suffix:
            candidate = root / "index.html"
        elif suffix.endswith("/"):
            candidate = root / suffix / "index.html"
        elif suffix.endswith("/index.html"):
            candidate = root / suffix
        else:
            candidate = root / suffix
        if candidate.is_file():
            return candidate
    return None


def _resolve_static_target(url_path: str, *, page_dir: Path) -> Tuple[str, Path | None]:
    if url_path.startswith("#") or url_path.startswith("mailto:"):
        return "anchor", None
    if url_path.startswith("http://") or url_path.startswith("https://"):
        return "external", None
    if url_path.startswith("/"):
        return "absolute", Path(url_path)
    return "relative", (page_dir / url_path).resolve()


def _producer_has_dispatch_target(reg) -> bool:
    if reg.controlled_failure:
        return True
    if reg.fallback_only:
        return True
    if reg.registration_only and reg.execution_mode == "model":
        return True
    return all(task in DISPATCHABLE_DETERMINISTIC_TASK_IDS for task in reg.supported_tasks)


def test_gitignore_covers_medical_sqlite_artifacts() -> None:
    probe = _REPO / "data/medical/pilot/nested/probe.db"
    for candidate in (
        "data/medical/pilot/nested/probe.db",
        "data/medical/synthetic_case/x.sqlite",
        "data/medical/follow_up_inbox.sqlite3",
    ):
        proc = subprocess.run(
            ["git", "check-ignore", "-v", candidate],
            cwd=_REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"expected git to ignore {candidate}: {proc.stderr or proc.stdout}"
    del probe


def _collect_main_medical_app_paths() -> Set[str]:
    """Paths from the same medical routers the production API server mounts."""
    from fastapi import FastAPI

    from src.api.medical_router_registry import mount_medical_routers

    app = FastAPI()
    mount_medical_routers(app)
    return _collect_app_paths(app)


def test_medical_api_routers_mounted_on_demo_or_main_app() -> None:
    """MEDX synthetic demo factory mounts workflow + hospital surfaces; main server mounts core /api/medx."""
    demo_app = create_medx_demo_app()
    demo_paths = _collect_app_paths(demo_app)
    main_paths = _collect_main_medical_app_paths()
    orphans: List[str] = []
    for name, router in _discover_medical_routers().items():
        paths = _router_paths(router)
        if not paths:
            continue
        on_demo = any(_path_mounted(p, demo_paths) for p in paths)
        on_main = any(_path_mounted(p, main_paths) for p in paths)
        if not (on_demo or on_main):
            orphans.append(name)
    assert not orphans, f"orphan medical routers (no route on main or demo app): {orphans}"


def test_medical_discovered_routers_match_main_or_demo_server() -> None:
    """MX-03 discovered routers must appear on the main API or synthetic demo app."""
    demo_app = create_medx_demo_app()
    app_paths = _collect_app_paths(demo_app) | _collect_main_medical_app_paths()
    failures: List[str] = []
    for name, router in _discover_medical_routers().items():
        for path in _router_paths(router):
            if not _path_mounted(path, app_paths):
                failures.append(f"{name}:{path}")
    assert not failures, "discovered router paths missing on main/demo apps:\n" + "\n".join(failures)


def test_static_html_pages_reachable_from_demo_app() -> None:
    from fastapi.testclient import TestClient

    client = TestClient(create_medx_demo_app())
    html_files = sorted(_STATIC_ROOT.rglob("*.html"))
    assert html_files, "expected MEDX static HTML under workflow/static"
    missing: List[str] = []
    for html in html_files:
        rel = html.relative_to(_STATIC_ROOT)
        url = _html_demo_url(rel)
        resp = client.get(url)
        if resp.status_code != 200:
            missing.append(f"{html.as_posix()} -> {url} ({resp.status_code})")
    assert not missing, "unreachable static HTML:\n" + "\n".join(missing)


def test_static_asset_hrefs_resolve_to_route_or_file() -> None:
    demo_app = create_medx_demo_app()
    app_paths = _collect_app_paths(demo_app)
    mounts = _demo_static_mounts()
    failures: List[str] = []

    for path in sorted(_STATIC_ROOT.rglob("*")):
        if path.suffix.lower() not in {".html", ".js"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        page_dir = path.parent
        for match in _HREF_RE.finditer(text):
            raw = match.group(1) or match.group(2)
            if not raw or "$" in raw or raw.startswith("#"):
                continue
            kind, resolved = _resolve_static_target(raw, page_dir=page_dir)
            if kind in {"anchor", "external"}:
                continue
            if kind == "absolute":
                target = resolved.as_posix()  # type: ignore[union-attr]
                if _path_mounted(_norm_path(target), app_paths) or _url_to_static_file(target, mounts):
                    continue
                failures.append(f"{path.relative_to(_STATIC_ROOT)}: {raw}")
            else:
                file_path: Path = resolved  # type: ignore[assignment]
                if file_path.is_file():
                    continue
                failures.append(f"{path.relative_to(_STATIC_ROOT)}: {raw} (missing file)")

    assert not failures, "unresolved static href/src/fetch targets:\n" + "\n".join(failures)


def test_task_router_producers_and_tasks_wired() -> None:
    cfg = load_task_router_config()
    registry = MedxProducerRegistry(cfg)
    assert callable(dispatch_deterministic_producer)

    producers = cfg.get("producers") or []
    producer_ids = [str(row.get("producer_id")) for row in producers if isinstance(row, dict)]
    assert producer_ids, "medx_task_router.yaml must declare producers"

    missing_dispatch: List[str] = []
    for pid in producer_ids:
        reg = registry.get(pid)
        assert reg is not None, f"missing registry entry for {pid}"
        if not _producer_has_dispatch_target(reg):
            missing_dispatch.append(pid)
    assert not missing_dispatch, f"producer_id without dispatch target: {missing_dispatch}"

    tasks = cfg.get("tasks") or {}
    uncovered: List[str] = []
    for task_id in tasks:
        if not registry.producers_for_task(task_id):
            uncovered.append(task_id)
    assert not uncovered, f"tasks without >=1 producer: {uncovered}"


def test_medx_engine_manifest_files_exist() -> None:
    engines_doc = load_engines_config()
    missing: List[str] = []
    for row in engines_doc.get("engines") or []:
        if not isinstance(row, dict):
            continue
        manifest = str(row.get("manifest") or "").strip()
        if not manifest:
            missing.append(str(row.get("engine_id")))
            continue
        path = _REPO / manifest
        if not path.is_file():
            missing.append(manifest)
    assert not missing, f"missing engine manifest files: {missing}"


def test_no_doubled_medical_api_prefixes() -> None:
    """Routers with an absolute /api/medical/ prefix must not be nested under /api/medx (integration fix, Waves 6-7)."""
    demo_app = create_medx_demo_app()
    paths = _collect_app_paths(demo_app) | _collect_main_medical_app_paths()
    doubled = sorted(p for p in paths if "/api/medx/api/" in p or "/api/medical/api/" in p)
    assert not doubled, f"doubled API prefixes: {doubled[:5]}"


def test_absolute_prefix_routers_mounted_at_their_prefix_on_main() -> None:
    """Every discovered router with prefix /api/medical/<name> is served at exactly that prefix on the main app."""
    from src.api.medical_router_registry import AUTO_MOUNT_PREFIX, discover_medical_routers

    main_paths = _collect_main_medical_app_paths()
    missing = []
    for item in discover_medical_routers():
        prefix = getattr(item.router, "prefix", "") or ""
        if item.ok and prefix.startswith(AUTO_MOUNT_PREFIX):
            if not any(p.startswith(prefix) for p in main_paths):
                missing.append(f"{item.module} ({prefix})")
    assert not missing, f"routers not mounted at their own prefix on the main app: {missing}"

