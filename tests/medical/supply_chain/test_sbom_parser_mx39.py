"""MX-39 — CycloneDX SBOM parsing."""

from __future__ import annotations

from pathlib import Path

from src.medical.supply_chain.sbom import (
    cyclonedx_document_from_components,
    load_cyclonedx_document,
    parse_cyclonedx_components,
    SbomComponent,
)

_FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "supply_chain" / "synthetic_sbom_allow.json"


def test_load_fixture_components() -> None:
    doc = load_cyclonedx_document(_FIXTURE)
    assert len(doc.components) == 2
    names = {c.name for c in doc.components}
    assert names == {"httpx", "fastapi"}
    httpx = next(c for c in doc.components if c.name == "httpx")
    assert httpx.licenses == ["BSD-3-Clause"]


def test_round_trip_builder() -> None:
    components = [SbomComponent(name="pkg", version="1.2.3", licenses=["Apache-2.0"])]
    payload = cyclonedx_document_from_components(components)
    parsed = parse_cyclonedx_components(payload)
    assert parsed[0].name == "pkg"
    assert parsed[0].licenses == ["Apache-2.0"]
