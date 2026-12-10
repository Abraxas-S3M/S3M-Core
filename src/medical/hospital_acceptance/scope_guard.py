"""Verify git diff stays within MEDX module boundaries for acceptance checkpoint."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple

_MEDX_PREFIXES: Tuple[str, ...] = (
    "src/medical/",
    "src/api/medical",
    "tests/medical/",
    "scripts/medical/",
    "docs/medical/",
    "configs/medical/",
    "fixtures/medical/",
)

# Repo hygiene files touched while extending MEDX may appear in diffs; still in policy scope.
_SCOPE_PATH_ALLOWLIST: Tuple[str, ...] = (".gitignore",)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def resolve_acceptance_baseline_ref() -> str:
    """Prefer merge-base with origin/main; fall back to pinned acceptance ref when offline."""
    root = _repo_root()
    from src.medical.hospital_acceptance.constants import MEDX_ACCEPTANCE_BASELINE_REF

    for base in ("origin/main", "main"):
        try:
            out = subprocess.check_output(
                ["git", "merge-base", base, "HEAD"],
                cwd=root,
                text=True,
                stderr=subprocess.DEVNULL,
            )
            ref = out.strip()
            if ref:
                return ref
        except Exception:
            continue
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", MEDX_ACCEPTANCE_BASELINE_REF],
            cwd=root,
            text=True,
        )
        return out.strip()
    except Exception:
        return MEDX_ACCEPTANCE_BASELINE_REF


def medx_scope_diff(*, baseline_ref: str) -> Dict[str, Any]:
    root = _repo_root()
    try:
        proc = subprocess.run(
            ["git", "diff", "--name-only", baseline_ref, "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        names = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "out_of_scope": [], "in_scope": []}

    in_scope: List[str] = []
    out_of_scope: List[str] = []
    for name in names:
        if name in _SCOPE_PATH_ALLOWLIST or any(name.startswith(p) for p in _MEDX_PREFIXES):
            in_scope.append(name)
        else:
            out_of_scope.append(name)
    return {
        "baseline_ref": baseline_ref,
        "ok": len(out_of_scope) == 0,
        "changed_files": names,
        "in_scope": in_scope,
        "out_of_scope": out_of_scope,
    }
