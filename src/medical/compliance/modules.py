"""Discover MEDX domain packages under ``src/medical`` for registry coverage checks."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_MEDICAL_ROOT = _REPO_ROOT / "src" / "medical"


def repo_root() -> Path:
    return _REPO_ROOT


def medical_root() -> Path:
    return _MEDICAL_ROOT


def list_medx_domain_modules() -> list[str]:
    """Return sorted domain directory names (one package per MEDX module)."""
    if not _MEDICAL_ROOT.is_dir():
        return []
    names: list[str] = []
    for child in sorted(_MEDICAL_ROOT.iterdir()):
        if not child.is_dir():
            continue
        if child.name.startswith("__"):
            continue
        if not (child / "__init__.py").is_file():
            continue
        names.append(child.name)
    return names
