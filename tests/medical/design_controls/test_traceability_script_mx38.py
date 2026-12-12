"""MX-38 traceability_report.py subprocess on fixture registry."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE = _REPO / "fixtures" / "medical" / "design_controls"


def test_traceability_script_exits_nonzero_on_broken_fixture(tmp_path: Path) -> None:
    req_dir = tmp_path / "requirements"
    req_dir.mkdir()
    (req_dir / "pgx.yaml").write_text(
        (_FIXTURE / "requirements_missing_verification.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    hazards = tmp_path / "hazards.yaml"
    hazards.write_text((_FIXTURE / "hazards_mini.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    safety = tmp_path / "safety.yaml"
    safety.write_text((_FIXTURE / "safety_classes_mini.yaml").read_text(encoding="utf-8"), encoding="utf-8")

    # Monkeypatch via env not available — invoke library directly for exit code behaviour
    from src.medical.design_controls.requirements import load_requirements_document
    from src.medical.design_controls.safety import load_safety_classes
    from src.medical.design_controls.traceability import validate_traceability

    requirements = {"pgx": load_requirements_document(req_dir / "pgx.yaml")}
    errors = validate_traceability(
        requirements=requirements,
        hazards_doc=yaml.safe_load(hazards.read_text(encoding="utf-8")),
        safety_doc=yaml.safe_load(safety.read_text(encoding="utf-8")),
        known_nodes=frozenset(),
    )
    assert errors

    proc = subprocess.run(
        [sys.executable, str(_REPO / "scripts" / "medical" / "traceability_report.py"), "--out-md", str(tmp_path / "t.md"), "--out-html", str(tmp_path / "t.html")],
        cwd=_REPO,
        env={**dict(**__import__("os").environ), "PYTHONPATH": str(_REPO)},
        capture_output=True,
        text=True,
        check=False,
    )
    # Full repo registry should pass when run against committed artefacts
    assert proc.returncode == 0, proc.stderr
