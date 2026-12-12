"""Parse CycloneDX SBOM documents for MEDX supply-chain gates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from pydantic import BaseModel, Field, ValidationError


class SbomComponent(BaseModel):
    """One package entry from a CycloneDX components list."""

    name: str
    version: str | None = None
    purl: str | None = None
    licenses: list[str] = Field(default_factory=list)
    bom_ref: str | None = None


class CycloneDxDocument(BaseModel):
    bom_format: str = "CycloneDX"
    spec_version: str | None = None
    components: list[SbomComponent] = Field(default_factory=list)


def _license_ids_from_entry(entry: Mapping[str, Any]) -> list[str]:
    found: list[str] = []
    lic = entry.get("license")
    if isinstance(lic, dict):
        lic_id = lic.get("id") or lic.get("name")
        if lic_id:
            found.append(str(lic_id))
    elif isinstance(lic, str) and lic.strip():
        found.append(lic.strip())
    expression = entry.get("expression")
    if isinstance(expression, str) and expression.strip():
        found.append(expression.strip())
    return found


def _licenses_from_component(raw: Mapping[str, Any]) -> list[str]:
    ids: list[str] = []
    block = raw.get("licenses")
    if isinstance(block, list):
        for item in block:
            if isinstance(item, dict):
                ids.extend(_license_ids_from_entry(item))
    single = raw.get("license")
    if isinstance(single, dict):
        ids.extend(_license_ids_from_entry(single))
    elif isinstance(single, str) and single.strip():
        ids.append(single.strip())
    # De-duplicate while preserving order.
    seen: set[str] = set()
    ordered: list[str] = []
    for lid in ids:
        norm = lid.strip()
        if not norm or norm in seen:
            continue
        seen.add(norm)
        ordered.append(norm)
    return ordered


def parse_cyclonedx_components(payload: Mapping[str, Any]) -> list[SbomComponent]:
    """Extract component licence metadata from a CycloneDX JSON mapping."""
    raw_components = payload.get("components")
    if not isinstance(raw_components, list):
        return []
    out: list[SbomComponent] = []
    for item in raw_components:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        out.append(
            SbomComponent(
                name=name.strip(),
                version=str(item["version"]).strip() if item.get("version") is not None else None,
                purl=str(item["purl"]).strip() if item.get("purl") else None,
                licenses=_licenses_from_component(item),
                bom_ref=str(item["bom-ref"]).strip() if item.get("bom-ref") else None,
            )
        )
    return out


def load_cyclonedx_document(path: Path | str) -> CycloneDxDocument:
    """Load CycloneDX JSON from disk and validate the envelope."""
    source = Path(path)
    raw_text = source.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{source}: invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{source}: SBOM root must be an object")
    components = parse_cyclonedx_components(payload)
    try:
        return CycloneDxDocument(
            bom_format=str(payload.get("bomFormat") or "CycloneDX"),
            spec_version=str(payload["specVersion"]) if payload.get("specVersion") else None,
            components=components,
        )
    except ValidationError as exc:
        raise ValueError(f"{source}: invalid CycloneDX envelope") from exc


def cyclonedx_document_from_components(components: Sequence[SbomComponent]) -> dict[str, Any]:
    """Build minimal CycloneDX JSON for tests and fixtures."""
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "components": [
            {
                "type": "library",
                "name": c.name,
                "version": c.version,
                "purl": c.purl,
                "licenses": [{"license": {"id": lic}} for lic in c.licenses],
            }
            for c in components
        ],
    }
