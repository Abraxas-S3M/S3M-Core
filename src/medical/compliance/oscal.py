"""OSCAL component-definition and SSP skeleton export for MEDX (MX-46)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.medical.compliance.modules import repo_root


def _new_uuid() -> str:
    return str(uuid.uuid4())


def _control_links(ctrl: dict[str, Any]) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    for item in ctrl.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("ref") or item.get("path") or "")
        if ref:
            links.append({"href": ref, "rel": str(item.get("type", "evidence"))})
    return links


def build_component_definition(controls_doc: dict[str, Any]) -> dict[str, Any]:
    """Map MEDX compliance register rows to an OSCAL 1.1-style component-definition."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    implemented: list[dict[str, Any]] = []
    for ctrl in controls_doc.get("controls") or []:
        if not isinstance(ctrl, dict):
            continue
        implemented.append(
            {
                "uuid": _new_uuid(),
                "control-id": str(ctrl.get("id", "")),
                "description": str(ctrl.get("title", "")),
                "props": [
                    {"name": "status", "value": str(ctrl.get("status", ""))},
                    {"name": "framework", "value": str(ctrl.get("framework", ""))},
                    {"name": "owner", "value": str(ctrl.get("owner", ""))},
                ],
                "links": _control_links(ctrl),
            }
        )
    return {
        "component-definition": {
            "uuid": _new_uuid(),
            "metadata": {
                "title": "MEDX compliance component definition",
                "last-modified": now,
                "version": "0.1.0",
                "oscal-version": "1.1.2",
                "roles": [{"id": "provider", "title": "MEDX engineering"}],
            },
            "components": [
                {
                    "uuid": _new_uuid(),
                    "type": "software",
                    "title": "Abraxas MEDX (S3M-Core medical modules)",
                    "description": "Synthetic healthcare AI platform — public engineering repository.",
                    "props": [
                        {
                            "name": "implementation-status",
                            "value": "partial",
                            "remarks": "See configs/medical/compliance_controls.yaml per-control status.",
                        }
                    ],
                    "control-implementations": [
                        {
                            "uuid": _new_uuid(),
                            "source": "configs/medical/compliance_controls.yaml",
                            "description": "MEDX internal compliance register (MX-33/MX-46).",
                            "implemented-requirements": implemented,
                        }
                    ],
                }
            ],
        }
    }


def build_ssp_skeleton() -> dict[str, Any]:
    """SSP placeholder for RMF assessors — operator completes system boundary and AO sign-off."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "system-security-plan": {
            "uuid": _new_uuid(),
            "metadata": {
                "title": "MEDX system security plan (skeleton)",
                "last-modified": now,
                "version": "0.0.1-draft",
                "oscal-version": "1.1.2",
                "remarks": "PLACEHOLDER — complete for DHA/FedRAMP-style submissions with AO and boundary.",
            },
            "import-profile": {"href": "NIST_SP-800-53_rev5_HIGH-baseline_profile.json"},
            "system-characteristics": {
                "system-ids": [{"identifier-type": "MEDX-internal", "id": "medx-synthetic-engineering"}],
                "system-name": "MEDX",
                "description": "Healthcare AI modules within S3M-Core (synthetic data only in public repo).",
                "security-sensitivity-level": {"prop": "fips-199", "value": "PLACEHOLDER"},
                "responsible-parties": [
                    {
                        "role-id": "system-owner",
                        "party-uuids": ["PLACEHOLDER-system-owner-uuid"],
                    }
                ],
                "system-information": {
                    "information-types": [
                        {
                            "title": "Synthetic PHI rehearsal",
                            "description": "No real PHI in public repository; production boundary is operator-defined.",
                            "confidentiality-impact": {"base": "PLACEHOLDER"},
                            "integrity-impact": {"base": "PLACEHOLDER"},
                            "availability-impact": {"base": "PLACEHOLDER"},
                        }
                    ]
                },
            },
        }
    }


def validate_component_definition_minimal(doc: dict[str, Any], schema_path: Path | None = None) -> list[str]:
    """Validate required OSCAL keys; use jsonschema when available, else structural checks."""
    target = schema_path or (repo_root() / "fixtures" / "medical" / "compliance" / "oscal_component_min.schema.json")
    errors: list[str] = []
    root = doc.get("component-definition")
    if not isinstance(root, dict):
        return ["missing component-definition root"]
    if not root.get("uuid"):
        errors.append("component-definition.uuid required")
    components = root.get("components")
    if not isinstance(components, list) or not components:
        errors.append("components must be a non-empty list")
        return errors
    comp0 = components[0]
    impl = comp0.get("control-implementations")
    if not isinstance(impl, list) or not impl:
        errors.append("control-implementations required")
        return errors
    reqs = impl[0].get("implemented-requirements")
    if not isinstance(reqs, list):
        errors.append("implemented-requirements must be a list")
    if target.is_file():
        try:
            import jsonschema  # type: ignore[import-untyped]
        except ImportError:
            return errors
        schema = json.loads(target.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        for err in sorted(validator.iter_errors(doc), key=lambda e: e.path):
            errors.append(err.message)
    return errors


def export_oscal_bundle(controls_doc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    return build_component_definition(controls_doc), build_ssp_skeleton()
