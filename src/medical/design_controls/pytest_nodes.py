"""Collect pytest node ids for traceability verification (offline subprocess)."""

from __future__ import annotations

import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from src.medical.design_controls.paths import repo_root


def medical_test_files_for_module(module: str) -> list[Path]:
    """Find likely test files for a MEDX module without importing the whole suite."""
    root = repo_root()
    base = root / "tests" / "medical"
    slug = module.lower()
    hits: list[Path] = []
    if not base.is_dir():
        return hits
    for path in sorted(base.rglob("test_*.py")):
        rel = path.relative_to(root).as_posix().lower()
        if slug in rel or slug.replace("_", "") in rel.replace("_", ""):
            hits.append(path)
    return hits


def collect_pytest_node_ids(
    *,
    test_paths: list[Path] | None = None,
    markers: str | None = "not slow and not browser",
) -> set[str]:
    """Return normalized node ids from ``pytest --collect-only``."""
    root = repo_root()
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "--collect-only",
        "-q",
    ]
    if markers:
        cmd.extend(["-m", markers])
    paths = test_paths or [root / "tests" / "medical"]
    cmd.extend(str(p) for p in paths)

    proc = subprocess.run(
        cmd,
        cwd=root,
        capture_output=True,
        text=True,
        env={**dict(**__import__("os").environ), "PYTHONPATH": str(root)},
        check=False,
    )
    if proc.returncode not in (0, 5):
        raise RuntimeError(
            f"pytest collection failed ({proc.returncode}): {proc.stderr[:500] or proc.stdout[:500]}"
        )
    nodes: set[str] = set()
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("="):
            continue
        if "::" not in line:
            continue
        # pytest -q collect prints paths like tests/foo.py::test_bar
        if line.startswith("<") or "error" in line.lower():
            continue
        parts = line.split()
        candidate = parts[0] if parts else line
        if "::" in candidate and candidate.endswith(".py") is False:
            nodes.add(_normalize_node_id(candidate))
    return nodes


@lru_cache(maxsize=1)
def all_medical_test_node_ids() -> frozenset[str]:
    return frozenset(collect_pytest_node_ids())


def _normalize_node_id(node_id: str) -> str:
    """Use repo-relative POSIX paths in node ids."""
    root = repo_root()
    if "::" not in node_id:
        return node_id.replace("\\", "/")
    file_part, rest = node_id.split("::", 1)
    path = Path(file_part)
    if path.is_absolute():
        try:
            file_part = str(path.relative_to(root)).replace("\\", "/")
        except ValueError:
            file_part = str(path).replace("\\", "/")
    else:
        file_part = file_part.replace("\\", "/")
    return f"{file_part}::{rest}"


def node_exists(node_id: str, known: set[str] | frozenset[str] | None = None) -> bool:
    pool = known if known is not None else all_medical_test_node_ids()
    return _normalize_node_id(node_id) in pool
