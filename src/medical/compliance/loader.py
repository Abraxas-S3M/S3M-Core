"""Load and validate MEDX compliance YAML registers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.medical.compliance.evidence import resolve_evidence_pointer
from src.medical.compliance.modules import list_medx_domain_modules, repo_root

_REGISTRY_REQUIRED = {
    "purpose",
    "users",
    "population",
    "outputs",
    "prohibited_actions",
    "device_rationale",
    "jurisdictions",
    "status",
}
_ALLOWED_STATUS = {"synthetic_engineering", "clinical_evaluation", "production_restricted"}

_CONTROL_REQUIRED = {"id", "framework", "title", "owner", "status", "evidence"}
_CONTROL_ALLOWED_STATUS = frozenset({"implemented", "partial", "planned", "organizational"})


def _load_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} must be a mapping")
    return raw


def validate_intended_use_registry_document(doc: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    modules = doc.get("modules")
    if not isinstance(modules, dict):
        return ["modules must be a mapping"]
    for name, entry in modules.items():
        if not isinstance(entry, dict):
            errors.append(f"{name}: entry must be a mapping")
            continue
        missing = _REGISTRY_REQUIRED - set(entry.keys())
        if missing:
            errors.append(f"{name}: missing {sorted(missing)}")
        status = entry.get("status")
        if status not in _ALLOWED_STATUS:
            errors.append(f"{name}: invalid status {status!r}")
        for field in ("users", "outputs", "prohibited_actions", "jurisdictions"):
            val = entry.get(field)
            if val is not None and not isinstance(val, list):
                errors.append(f"{name}: {field} must be a list")

    expected = set(list_medx_domain_modules())
    missing_modules = sorted(expected - set(modules.keys()))
    extra_modules = sorted(set(modules.keys()) - expected)
    if missing_modules:
        errors.append(f"missing registry entries for modules: {missing_modules}")
    if extra_modules:
        errors.append(f"unknown module keys (no src/medical package): {extra_modules}")
    return errors


def validate_compliance_controls_document(doc: dict[str, Any], *, repo: Path | None = None) -> list[str]:
    errors: list[str] = []
    controls = doc.get("controls")
    if not isinstance(controls, list):
        return ["controls must be a list"]
    seen_ids: set[str] = set()
    root = repo or repo_root()
    for idx, ctrl in enumerate(controls):
        if not isinstance(ctrl, dict):
            errors.append(f"controls[{idx}] must be a mapping")
            continue
        missing = _CONTROL_REQUIRED - set(ctrl.keys())
        if missing:
            errors.append(f"{ctrl.get('id', idx)}: missing {sorted(missing)}")
        status = ctrl.get("status")
        if status not in _CONTROL_ALLOWED_STATUS:
            errors.append(f"{ctrl.get('id', idx)}: invalid status {status!r}")
        cid = str(ctrl.get("id", ""))
        if cid in seen_ids:
            errors.append(f"duplicate control id: {cid}")
        seen_ids.add(cid)
        evidence = ctrl.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"{cid}: evidence must be a non-empty list")
            continue
        for ev_idx, item in enumerate(evidence):
            if not isinstance(item, dict):
                errors.append(f"{cid} evidence[{ev_idx}] must be a mapping")
                continue
            resolution = resolve_evidence_pointer(root, item)
            if not resolution.ok:
                errors.append(f"{cid} evidence[{ev_idx}]: {resolution.detail}")
    return errors


def load_intended_use_registry(path: Path | None = None) -> dict[str, Any]:
    target = path or (repo_root() / "configs" / "medical" / "intended_use_registry.yaml")
    return _load_yaml(target)


def load_compliance_controls(path: Path | None = None) -> dict[str, Any]:
    target = path or (repo_root() / "configs" / "medical" / "compliance_controls.yaml")
    return _load_yaml(target)
