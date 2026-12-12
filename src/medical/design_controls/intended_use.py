"""Load per-module intended-use YAML documents."""

from __future__ import annotations

from typing import Any

import yaml

from src.medical.design_controls.paths import intended_use_dir


def list_intended_use_modules() -> list[str]:
    names: list[str] = []
    for path in sorted(intended_use_dir().glob("*.yaml")):
        if path.name == "_schema.yaml":
            continue
        names.append(path.stem)
    return names


def load_intended_use(module: str) -> dict[str, Any]:
    path = intended_use_dir() / f"{module}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} must be a mapping")
    return raw


def load_all_intended_use() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name in list_intended_use_modules():
        out[name] = load_intended_use(name)
    return out
