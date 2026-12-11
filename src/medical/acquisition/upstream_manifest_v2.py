"""Upstream acquisition manifest v2 — catalog metadata only; no clone or install."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from src.medical.config import load_sources_catalog

ALLOWED_INTEGRATION_MODES = frozenset({"service", "library", "schema", "reference"})
FORBIDDEN_INTEGRATION_MODE = "vendored"

REQUIRED_COMPONENT_KEYS = frozenset(
    {"id", "repo", "purpose", "licence", "integration_mode", "pinned_sha", "security_review"}
)


def load_manifest_doc() -> Dict[str, Any]:
    doc = load_sources_catalog()
    section = doc.get("upstream_acquisition_v2")
    return section if isinstance(section, dict) else {}


def list_v2_components() -> List[Dict[str, Any]]:
    section = load_manifest_doc()
    rows = section.get("components") or []
    return [r for r in rows if isinstance(r, dict)]


def list_data_license_notes() -> List[Dict[str, Any]]:
    section = load_manifest_doc()
    rows = section.get("data_license_notes") or []
    return [r for r in rows if isinstance(r, dict)]


def validate_components(components: Sequence[Mapping[str, Any]]) -> List[str]:
    """Return human-readable validation errors (empty if valid)."""
    errors: List[str] = []
    seen_ids: set[str] = set()
    for idx, row in enumerate(components):
        prefix = f"components[{idx}]"
        cid = str(row.get("id") or "").strip()
        if not cid:
            errors.append(f"{prefix}: missing id")
            continue
        if cid in seen_ids:
            errors.append(f"{prefix}: duplicate id {cid!r}")
        seen_ids.add(cid)

        missing = REQUIRED_COMPONENT_KEYS - set(row.keys())
        if missing:
            errors.append(f"{prefix} ({cid}): missing keys {sorted(missing)}")

        mode = str(row.get("integration_mode") or "").strip().lower()
        if mode == FORBIDDEN_INTEGRATION_MODE:
            errors.append(f"{prefix} ({cid}): integration_mode must not be vendored")
        elif mode not in ALLOWED_INTEGRATION_MODES:
            errors.append(
                f"{prefix} ({cid}): integration_mode {mode!r} not in {sorted(ALLOWED_INTEGRATION_MODES)}"
            )

        for key in ("purpose", "licence", "repo", "pinned_sha", "security_review"):
            if not str(row.get(key) or "").strip():
                errors.append(f"{prefix} ({cid}): empty {key}")

    return errors


def cyclonedx_bom(*, components: Sequence[Mapping[str, Any]] | None = None) -> Dict[str, Any]:
    """Emit a CycloneDX 1.5-style BOM JSON document for MEDX upstream v2 entries."""
    rows = list(components) if components is not None else list_v2_components()
    errors = validate_components(rows)
    if errors:
        raise ValueError("invalid upstream acquisition v2 manifest: " + "; ".join(errors))

    bom_components: List[Dict[str, Any]] = []
    for row in rows:
        repo = str(row.get("repo") or "")
        name = repo.split("/")[-1] if "/" in repo else repo
        bom_components.append(
            {
                "type": "library",
                "name": name,
                "group": repo.rsplit("/", 1)[0] if "/" in repo else "",
                "version": str(row.get("pinned_sha") or ""),
                "description": str(row.get("purpose") or ""),
                "licenses": [{"license": {"id": str(row.get("licence") or "")}}],
                "purl": f"pkg:github/{repo}@{row.get('pinned_sha')}",
                "properties": [
                    {"name": "medx:integration_mode", "value": str(row.get("integration_mode") or "")},
                    {"name": "medx:security_review", "value": str(row.get("security_review") or "")},
                    {"name": "medx:component_id", "value": str(row.get("id") or "")},
                ],
            }
        )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": "urn:uuid:medx-upstream-acquisition-v2",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            "component": {
                "type": "application",
                "name": "Abraxas S3M MEDX",
                "description": "Upstream open-source acquisition manifest v2 (MX-04)",
            },
            "properties": [
                {"name": "medx:manifest_section", "value": "upstream_acquisition_v2"},
            ],
        },
        "components": bom_components,
    }


def manifest_health() -> Tuple[bool, List[str]]:
    errors = validate_components(list_v2_components())
    return (len(errors) == 0, errors)
