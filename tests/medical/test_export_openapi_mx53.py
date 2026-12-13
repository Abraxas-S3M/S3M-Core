"""MX-53 OpenAPI export includes new front-end support paths."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_export_openapi_includes_new_paths(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    repo = Path(__file__).resolve().parents[2]
    subprocess.run(
        [sys.executable, str(repo / "scripts/medical/export_openapi.py"), "--out", str(out)],
        check=True,
        cwd=str(repo),
        env={**__import__("os").environ, "PYTHONPATH": str(repo)},
    )
    spec = json.loads(out.read_text(encoding="utf-8"))
    paths = spec.get("paths") or {}
    assert "/api/medical/identity/session" in paths
    assert "/api/medical/regulatory/functions" in paths
    assert "/api/medx/scheduling/worklist" in paths
