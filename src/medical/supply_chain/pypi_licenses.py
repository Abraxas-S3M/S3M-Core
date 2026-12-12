"""Resolve wheel licence metadata for CycloneDX components (CI may use live PyPI JSON)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Mapping

from src.medical.supply_chain.licence_policy import _normalize_spdx
from src.medical.supply_chain.sbom import CycloneDxDocument, SbomComponent, load_cyclonedx_document

_CLASSIFIER_PREFIX = "License :: "


def licenses_from_pypi_payload(payload: Mapping[str, Any]) -> list[str]:
    info = payload.get("info")
    if not isinstance(info, dict):
        return []
    ids: list[str] = []
    license_field = info.get("license")
    if isinstance(license_field, str) and license_field.strip():
        ids.append(license_field.strip())
    classifiers = info.get("classifiers")
    if isinstance(classifiers, list):
        for row in classifiers:
            if isinstance(row, str) and row.startswith(_CLASSIFIER_PREFIX):
                ids.append(row[len(_CLASSIFIER_PREFIX) :].strip())
    return [_normalize_spdx(v) for v in ids if v.strip()]


def fetch_pypi_licenses(name: str, version: str, *, timeout_s: float = 15.0) -> list[str]:
    """Fetch licence strings from PyPI JSON API (runtime/CI only — not used in unit tests)."""
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "-", name)
    url = f"https://pypi.org/pypi/{safe_name}/{version}/json"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.load(resp)
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError):
        return []
    if not isinstance(payload, dict):
        return []
    found = licenses_from_pypi_payload(payload)
    deduped: list[str] = []
    seen: set[str] = set()
    for lic in found:
        if lic in seen:
            continue
        seen.add(lic)
        deduped.append(lic)
    return deduped


def load_license_cache(path: str | None) -> dict[str, list[str]]:
    if not path:
        return {}
    import yaml
    from pathlib import Path

    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        return {}
    packages = doc.get("packages")
    if not isinstance(packages, dict):
        return {}
    out: dict[str, list[str]] = {}
    for key, value in packages.items():
        if isinstance(value, list):
            out[str(key)] = [str(v) for v in value]
    return out


def _cache_key(component: SbomComponent) -> str:
    version = component.version or ""
    return f"{component.name}=={version}"


def enrich_document_licenses(
    document: CycloneDxDocument,
    *,
    cache: Mapping[str, list[str]] | None = None,
    fetcher: Any | None = None,
) -> CycloneDxDocument:
    """Fill missing component licences using cache entries and optional fetcher."""
    cache_map = dict(cache or {})
    fetch = fetcher or fetch_pypi_licenses
    enriched: list[SbomComponent] = []
    for component in document.components:
        licenses = list(component.licenses)
        if not licenses:
            cached = cache_map.get(_cache_key(component))
            if cached:
                licenses = list(cached)
            elif component.version:
                licenses = list(fetch(component.name, component.version))
        enriched.append(
            SbomComponent(
                name=component.name,
                version=component.version,
                purl=component.purl,
                licenses=licenses,
                bom_ref=component.bom_ref,
            )
        )
    return CycloneDxDocument(
        bom_format=document.bom_format,
        spec_version=document.spec_version,
        components=enriched,
    )


def enrich_sbom_file(
    sbom_path: str,
    output_path: str,
    *,
    cache_path: str | None = None,
    offline_only: bool = False,
) -> CycloneDxDocument:
    doc = load_cyclonedx_document(sbom_path)
    cache = load_license_cache(cache_path)
    fetcher = None if offline_only else fetch_pypi_licenses
    enriched = enrich_document_licenses(doc, cache=cache, fetcher=fetcher)
    from src.medical.supply_chain.sbom import cyclonedx_document_from_components
    import json
    from pathlib import Path

    Path(output_path).write_text(
        json.dumps(cyclonedx_document_from_components(enriched.components), indent=2),
        encoding="utf-8",
    )
    return enriched
