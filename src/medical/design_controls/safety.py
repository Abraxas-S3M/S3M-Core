"""IEC 62304 software safety classification registry."""

from __future__ import annotations

from typing import Any

import yaml

from src.medical.design_controls.intended_use import list_intended_use_modules
from src.medical.design_controls.paths import safety_classes_path
from src.medical.design_controls.requirements import safety_class_id

# Modules that could influence dosing, diagnosis, or patient-facing clinical content.
_DEVICE_CANDIDATE_HINTS = frozenset(
    {
        "pgx",
        "interactions",
        "precision",
        "precision_diagnostics",
        "precision_ui",
        "med_rec",
        "patient_companion",
        "rpm",
        "imaging_follow_up",
        "genomics_review",
        "integrative",
        "care_plans",
        "payer",
        "model_gateway",
        "knowledge",
        "literature",
    }
)

_CLASS_B_DEFAULTS = frozenset(_DEVICE_CANDIDATE_HINTS)


def default_safety_classes_document() -> dict[str, Any]:
    classes: list[dict[str, Any]] = []
    for module in list_intended_use_modules():
        device_candidate = module in _DEVICE_CANDIDATE_HINTS
        iec = "B" if module in _CLASS_B_DEFAULTS else "A"
        note = None
        if device_candidate and iec == "A":
            note = "Device-candidate module cannot remain class A without clinical safety review."
            iec = "B"
        rationale = (
            "Synthetic engineering scaffold; offline fixtures only until human classification review."
            if not device_candidate
            else "May contribute to clinical decision-support drafts; fail-closed gates and human review required."
        )
        entry: dict[str, Any] = {
            "id": safety_class_id(module),
            "module": module,
            "iec_62304_class": iec,
            "device_candidate": device_candidate,
            "rationale": rationale,
            "status": "draft",
        }
        if note:
            entry["note"] = note
        classes.append(entry)
    return {"status": "draft", "classes": classes}


def load_safety_classes(path=None) -> dict[str, Any]:
    target = path or safety_classes_path()
    return yaml.safe_load(target.read_text(encoding="utf-8"))


def module_to_iec_class(doc: dict[str, Any]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for entry in doc.get("classes") or []:
        if not isinstance(entry, dict):
            continue
        module = entry.get("module")
        iec = entry.get("iec_62304_class")
        if isinstance(module, str) and isinstance(iec, str):
            mapping[module] = iec.upper()
    return mapping
