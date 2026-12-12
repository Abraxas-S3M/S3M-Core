"""ISO 14971-style hazard register."""

from __future__ import annotations

from typing import Any

import yaml

from src.medical.design_controls.paths import hazards_path


def load_hazards(path=None) -> dict[str, Any]:
    target = path or hazards_path()
    return yaml.safe_load(target.read_text(encoding="utf-8"))


def validate_hazards_document(doc: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    hazards = doc.get("hazards")
    if not isinstance(hazards, list):
        return ["hazards must be a list"]
    seen: set[str] = set()
    for idx, h in enumerate(hazards):
        if not isinstance(h, dict):
            errors.append(f"hazards[{idx}] must be a mapping")
            continue
        hid = str(h.get("id", ""))
        if not hid:
            errors.append(f"hazards[{idx}] missing id")
            continue
        if hid in seen:
            errors.append(f"duplicate hazard id: {hid}")
        seen.add(hid)
        for field in (
            "hazard",
            "sequence_of_events",
            "hazardous_situation",
            "harm",
            "severity",
            "probability",
            "risk_controls",
            "residual_risk",
            "owner",
        ):
            if field not in h:
                errors.append(f"{hid}: missing {field}")
        controls = h.get("risk_controls")
        if controls is not None and not isinstance(controls, list):
            errors.append(f"{hid}: risk_controls must be a list")
    return errors


def hazard_index(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for h in doc.get("hazards") or []:
        if isinstance(h, dict) and h.get("id"):
            out[str(h["id"])] = h
    return out
