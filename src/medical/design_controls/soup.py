"""SOUP report from CycloneDX SBOM plus MEDX upstream catalog."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from src.medical.design_controls.paths import repo_root


def load_cyclonedx_sbom(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("SBOM must be a JSON object")
    return raw


def load_medx_sources(path: Path | None = None) -> dict[str, Any]:
    target = path or (repo_root() / "configs" / "medical" / "medx_sources.yaml")
    doc = yaml.safe_load(target.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("medx_sources.yaml must be a mapping")
    return doc


def _safety_relevance(name: str, purpose: str) -> str:
    lower = f"{name} {purpose}".lower()
    if any(k in lower for k in ("fhir", "clinical", "med", "pgx", "pharm", "patient")):
        return "Clinical interoperability or decision-support dependency — version drift may change outputs."
    if any(k in lower for k in ("crypto", "tls", "security", "oqs")):
        return "Security-critical SOUP — vulnerability monitoring required."
    return "Engineering support component — monitor for supply-chain and licence anomalies."


def build_soup_markdown(*, sbom: dict[str, Any], sources: dict[str, Any]) -> str:
    lines = [
        "# MEDX software of unknown provenance (SOUP)",
        "",
        "Generated offline from CycloneDX SBOM and `configs/medical/medx_sources.yaml`.",
        "DRAFT — quality and regulatory review required.",
        "",
        "## Python/runtime components (SBOM)",
        "",
        "| Name | Version | Licence | Purpose | Safety relevance | Anomaly list |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    components = sbom.get("components") or []
    for comp in components:
        if not isinstance(comp, dict):
            continue
        name = str(comp.get("name", ""))
        version = str(comp.get("version", "") or comp.get("purl", ""))
        licences = comp.get("licenses") or []
        licence = ""
        if licences and isinstance(licences[0], dict):
            lic = licences[0].get("license") or {}
            licence = str(lic.get("id") or lic.get("name") or "")
        purpose = str(comp.get("description") or "Runtime dependency")
        lines.append(
            f"| {name} | {version} | {licence} | {purpose} | "
            f"{_safety_relevance(name, purpose)} | https://github.com/advisories |"
        )

    lines.extend(["", "## Pinned upstream source repos (medx_sources.yaml)", ""])
    for repo in sources.get("source_repos") or []:
        if not isinstance(repo, dict):
            continue
        name = str(repo.get("name", ""))
        version = str(repo.get("upstream_commit", ""))[:12]
        licence = str(repo.get("license_review", ""))
        purpose = str(repo.get("purpose", ""))
        lines.append(
            f"- **{name}** @ `{version}` — {purpose} (licence review: {licence})"
        )

    lines.extend(["", "## Model acquisition catalog entries", ""])
    for model in sources.get("models") or []:
        if not isinstance(model, dict):
            continue
        lines.append(
            f"- **{model.get('id')}** — {model.get('intended_role')} "
            f"(licence: {model.get('license')}, inference_enabled: {model.get('inference_enabled')})"
        )

    lines.append("")
    return "\n".join(lines)
