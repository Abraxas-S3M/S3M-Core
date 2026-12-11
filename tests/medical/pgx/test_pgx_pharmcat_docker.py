"""PharmCAT Docker invocation contract (mocked — no container in CI)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.medical.pgx.pharmcat_adapter import run_pharmcat_docker


def test_docker_run_uses_network_none(tmp_path: Path) -> None:
    vcf = tmp_path / "sample.vcf"
    vcf.write_text("##fileformat=VCFv4.2\n", encoding="utf-8")
    out_json = tmp_path / "pharmcat.report.json"
    payload = (
        '{"pharmcatVersion":"test","geneResults":[{"gene":"CYP2C19","phenotype":"normal_metabolizer"}]}'
    )
    captured: list[list[str]] = []

    def fake_run(cmd, **kwargs):  # type: ignore[no-untyped-def]
        captured.append(cmd)
        out_json.write_text(payload, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    phenotypes = run_pharmcat_docker(
        vcf,
        config={"docker_image": "pgkb/pharmcat:2.15.4", "network_disabled": True},
        runner=fake_run,
        work_dir=tmp_path,
    )
    assert captured
    assert "--network" in captured[0] and "none" in captured[0]
    assert phenotypes[0].gene == "CYP2C19"
