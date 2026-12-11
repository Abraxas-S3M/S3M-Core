#!/usr/bin/env python3
"""Scaffold a new MEDX domain for parallel agent development (MX-03)."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(path)
    path.write_text(content, encoding="utf-8")


def scaffold(name: str, *, repo_root: Path | None = None) -> list[Path]:
    if not _NAME_RE.match(name):
        raise ValueError("domain name must match ^[a-z][a-z0-9_]*$")
    root = repo_root or _REPO
    created: list[Path] = []
    class_name = "".join(part.capitalize() for part in name.split("_"))

    pkg = root / "src" / "medical" / name
    for fname, body in {
        "__init__.py": f'"""MEDX domain `{name}` — synthetic engineering scaffold."""\n',
        "models.py": (
            '"""Pydantic models for synthetic `%s` workflows."""\n\n'
            "from __future__ import annotations\n\n"
            "from pydantic import BaseModel, Field\n\n\n"
            "class %sHealthResponse(BaseModel):\n"
            '    status: str = Field(default="ok")\n'
            '    domain: str = Field(default="%s")\n'
            '    draft_notice: str = Field(default="DRAFT — clinician review required")\n'
        )
        % (name, "".join(part.capitalize() for part in name.split("_")), name),
        "store.py": (
            '"""SQLite store placeholder for `%s` (runtime path under data/medical/)."""\n\n'
            "from __future__ import annotations\n\n"
            "from pathlib import Path\n\n\n"
            "class %sStore:\n"
            "    def __init__(self, db_path: str | None = None) -> None:\n"
            '        self.db_path = Path(db_path or "data/medical/%s/store.db")\n'
            "        self.db_path.parent.mkdir(parents=True, exist_ok=True)\n"
        )
        % (name, "".join(part.capitalize() for part in name.split("_")), name),
        "service.py": (
            f'"""Service layer for `{name}` using platform hooks."""\n\n'
            "from __future__ import annotations\n\n"
            "from src.medical.platform_hooks import append_audit, require_consent, t\n"
            f"from src.medical.{name}.models import {class_name}HealthResponse\n"
            f"from src.medical.{name}.store import {class_name}Store\n\n\n"
            f"class {class_name}Service:\n"
            "    def __init__(self) -> None:\n"
            f"        self._store = {class_name}Store()\n\n"
            f'    @require_consent(category="care_coordination", purpose="{name}_health")\n'
            f"    def health(self, *, principal, patient_ref: str = \"synthetic\") -> {class_name}HealthResponse:\n"
            f'        append_audit("{name}", "health_check", {{"patient_ref": patient_ref}})\n'
            f'        _ = t("{name}.health.banner", locale="en")\n'
            f"        return {class_name}HealthResponse()\n"
        ),
        "authz.py": (
            '"""Authorization helpers for `%s` (synthetic principals only)."""\n\n'
            "from __future__ import annotations\n\n"
            "from fastapi import HTTPException\n\n"
            "from src.medical.workflow.capabilities import MedxCapability\n"
            "from src.medical.workflow.principal import MedxWorkflowPrincipal\n\n\n"
            "def require_%s_reader(principal: MedxWorkflowPrincipal) -> None:\n"
            "    if not principal.has_capability(MedxCapability.READ):\n"
            '        raise HTTPException(status_code=403, detail="MEDX %s read capability required")\n'
        )
        % (name, name.replace("-", "_"), name),
    }.items():
        path = pkg / fname
        _write(path, body)
        created.append(path)

    routes_path = root / "src" / "api" / f"medical_{name}_routes.py"
    _write(
        routes_path,
        (
            f'"""MEDX {name} API routes."""\n\n'
            "from __future__ import annotations\n\n"
            "from fastapi import APIRouter, Depends\n\n"
            f"from src.medical.{name}.authz import require_{name}_reader\n"
            f"from src.medical.{name}.models import {class_name}HealthResponse\n"
            f"from src.medical.{name}.service import {class_name}Service\n"
            "from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal\n"
            "from src.medical.workflow.principal import MedxWorkflowPrincipal\n\n"
            f'{name}_router = APIRouter(prefix="/api/medical/{name}", tags=["MEDX {class_name}"])\n'
            f"router = {name}_router\n\n\n"
            f'@router.get("/health", response_model={class_name}HealthResponse)\n'
            f"async def {name}_health(\n"
            "    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),\n"
            f") -> {class_name}HealthResponse:\n"
            f"    require_{name}_reader(principal)\n"
            f"    return {class_name}Service().health(principal=principal)\n"
        ),
    )
    created.append(routes_path)

    test_path = root / "tests" / "medical" / name / f"test_{name}_smoke.py"  # unique basename: test dirs have no __init__.py
    _write(
        test_path,
        (
            "from fastapi.testclient import TestClient\n"
            "from fastapi import FastAPI\n\n"
            "from src.api.medical_%s_routes import router\n\n\n"
            "def test_%s_health_smoke() -> None:\n"
            "    app = FastAPI()\n"
            "    app.include_router(router)\n"
            "    client = TestClient(app)\n"
            '    resp = client.get("/api/medical/%s/health")\n'
            "    assert resp.status_code == 200\n"
            '    assert resp.json()[\"domain\"] == \"%s\"\n'
        )
        % (name, name, name, name),
    )
    created.append(test_path)

    for locale, title in (("en", f"{name} (synthetic)"), ("ar", f"{name} (وهمي)")):
        i18n_path = root / "configs" / "medical" / "i18n" / f"{name}.{locale}.json"
        _write(
            i18n_path,
            '{\n  "health.banner": "' + title + ' — DRAFT — clinician review required"\n}\n',
        )
        created.append(i18n_path)

    intended_path = root / "docs" / "medical" / "intended_use" / f"{name}.yaml"
    _write(
        intended_path,
        (
            f"module: {name}\n"
            f"purpose: Synthetic engineering domain `{name}`.\n"
            "users: [workflow_operator]\n"
            "population: Synthetic fixtures only.\n"
            "outputs:\n"
            "  - Health endpoint (DRAFT — clinician review required)\n"
            "prohibited_actions:\n"
            "  - Clinical decision automation\n"
            "device_rationale: Scaffold for parallel agents.\n"
            "jurisdictions: [engineering_lab]\n"
            "status: synthetic_engineering\n"
        ),
    )
    created.append(intended_path)
    return created


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create a new MEDX domain skeleton.")
    parser.add_argument("name", help="snake_case domain name")
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=_REPO,
        help="Repository root (defaults to S3M-Core checkout)",
    )
    args = parser.parse_args(argv)
    paths = scaffold(args.name, repo_root=args.repo_root)
    print("Created:")
    for path in paths:
        print(f"  {path.relative_to(args.repo_root)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
