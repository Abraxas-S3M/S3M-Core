"""MX-04 upstream acquisition manifest v2 — YAML catalog validation (no network)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from src.medical.acquisition.upstream_manifest_v2 import (
    ALLOWED_INTEGRATION_MODES,
    FORBIDDEN_INTEGRATION_MODE,
    cyclonedx_bom,
    list_v2_components,
    manifest_health,
)
from src.medical.config import load_sources_catalog

_REPO = Path(__file__).resolve().parents[2]
_EXPECTED_COMPONENT_IDS = frozenset(
    {
        "pharmcat",
        "hgvs",
        "vrs_python",
        "presidio",
        "fhir_tools_anonymization",
        "livekit_server",
        "livekit_python_sdk",
        "faster_whisper",
        "openmhealth_schemas",
        "fhirclient",
        "liboqs_python",
    }
)


def test_manifest_section_present() -> None:
    doc = load_sources_catalog()
    section = doc.get("upstream_acquisition_v2")
    assert isinstance(section, dict)
    assert isinstance(section.get("components"), list)
    assert len(section["components"]) == len(_EXPECTED_COMPONENT_IDS)


def test_every_component_has_required_fields_and_no_vendored_mode() -> None:
    ok, errors = manifest_health()
    assert ok, errors
    ids = {str(c.get("id")) for c in list_v2_components()}
    assert ids == _EXPECTED_COMPONENT_IDS
    for row in list_v2_components():
        mode = str(row.get("integration_mode") or "")
        assert mode in ALLOWED_INTEGRATION_MODES
        assert mode != FORBIDDEN_INTEGRATION_MODE
        assert str(row.get("pinned_sha") or "").strip()
        assert str(row.get("security_review") or "").strip()


def test_cyclonedx_bom_shape() -> None:
    bom = cyclonedx_bom()
    assert bom["bomFormat"] == "CycloneDX"
    assert len(bom["components"]) == len(_EXPECTED_COMPONENT_IDS)
    for comp in bom["components"]:
        assert comp.get("licenses")


def test_upstream_sbom_script_emits_json(tmp_path: Path) -> None:
    out = tmp_path / "sbom.json"
    script = _REPO / "scripts" / "medical" / "upstream_sbom.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--output", str(out)],
        cwd=str(_REPO),
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["specVersion"] == "1.5"
    assert len(data["components"]) == len(_EXPECTED_COMPONENT_IDS)
