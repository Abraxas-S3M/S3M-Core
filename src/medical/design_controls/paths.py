"""Filesystem paths for MEDX design-control artefacts."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]


def repo_root() -> Path:
    return _REPO_ROOT


def design_controls_root() -> Path:
    return _REPO_ROOT / "docs" / "medical" / "design_controls"


def requirements_dir() -> Path:
    return design_controls_root() / "requirements"


def intended_use_dir() -> Path:
    return _REPO_ROOT / "docs" / "medical" / "intended_use"


def hazards_path() -> Path:
    return design_controls_root() / "hazards.yaml"


def safety_classes_path() -> Path:
    return design_controls_root() / "safety_classes.yaml"
