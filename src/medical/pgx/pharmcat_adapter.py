"""PharmCAT isolated-container adapter — parse phenotype JSON; no network in container."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

import yaml

from src.medical.pgx.models import PgxPhenotype, PgxPhenotypeSource

_LOG = logging.getLogger("medx.pgx.pharmcat")

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_CONFIG = _REPO_ROOT / "configs" / "medical" / "pgx_pharmcat.yaml"
_RECORDED_FIXTURE = _REPO_ROOT / "fixtures" / "medical" / "pgx" / "pharmcat_recorded_output.json"


class PharmcatConfigError(RuntimeError):
    """Missing or invalid PharmCAT deployment config."""


def load_pharmcat_config(path: Optional[Path] = None) -> Dict[str, Any]:
    cfg_path = path or _DEFAULT_CONFIG
    if not cfg_path.is_file():
        raise PharmcatConfigError(f"PharmCAT config missing: {cfg_path}")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    section = raw.get("pharmcat")
    if not isinstance(section, dict):
        raise PharmcatConfigError("pgx_pharmcat.yaml must contain a pharmcat mapping")
    image = str(section.get("docker_image") or "").strip()
    if not image:
        raise PharmcatConfigError("pharmcat.docker_image is required")
    return section


def parse_pharmcat_report(
    payload: Mapping[str, Any],
    *,
    source_lab: str = "",
    called_by: PgxPhenotypeSource = PgxPhenotypeSource.PHARMCAT,
) -> List[PgxPhenotype]:
    """Map PharmCAT JSON report to MEDX phenotype rows."""
    version = str(payload.get("pharmcatVersion") or payload.get("version") or "").strip()
    rows = payload.get("geneResults") or payload.get("genes") or []
    if not isinstance(rows, list):
        raise ValueError("PharmCAT report geneResults must be a list")
    out: List[PgxPhenotype] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        gene = str(row.get("gene") or "").strip().upper()
        pheno = str(row.get("phenotype") or "").strip().lower().replace(" ", "_")
        if not gene or not pheno:
            continue
        diplotype = str(row.get("diplotype") or row.get("genotype") or "").strip()
        score_raw = row.get("activityScore")
        activity_score = float(score_raw) if score_raw is not None else None
        out.append(
            PgxPhenotype(
                gene=gene,
                diplotype=diplotype,
                phenotype=pheno,
                activity_score=activity_score,
                source_lab=source_lab,
                called_by=called_by,
                pharmcat_version=version,
            )
        )
    return out


def load_recorded_pharmcat_report(path: Optional[Path] = None) -> List[PgxPhenotype]:
    fixture = path or _RECORDED_FIXTURE
    doc = json.loads(fixture.read_text(encoding="utf-8"))
    return parse_pharmcat_report(doc, source_lab="recorded_fixture")


def run_pharmcat_docker(
    vcf_path: Path,
    *,
    config: Optional[Mapping[str, Any]] = None,
    runner: Optional[Callable[..., subprocess.CompletedProcess[str]]] = None,
    work_dir: Optional[Path] = None,
) -> List[PgxPhenotype]:
    """
    Execute PharmCAT in an isolated container (``--network none``).

    Tests inject ``runner`` or rely on ``load_recorded_pharmcat_report`` instead of live Docker.
    """
    if not vcf_path.is_file():
        raise FileNotFoundError(f"VCF not found: {vcf_path}")
    cfg = dict(config or load_pharmcat_config())
    image = str(cfg["docker_image"])
    output_name = str(cfg.get("output_filename") or "pharmcat.report.json")
    net_off = bool(cfg.get("network_disabled", True))

    work = work_dir or vcf_path.parent
    out_path = work / output_name
    if out_path.exists():
        out_path.unlink()

    cmd = [
        "docker",
        "run",
        "--rm",
        "-v",
        f"{vcf_path.resolve()}:/input/sample.vcf:ro",
        "-v",
        f"{work.resolve()}:/output:rw",
    ]
    if net_off:
        cmd.extend(["--network", "none"])
    cmd.extend([image, "--vcf", "/input/sample.vcf", "--outputDir", "/output"])

    run = runner or subprocess.run
    proc = run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        _LOG.error("PharmCAT container failed: %s", (proc.stderr or proc.stdout or "")[:500])
        raise RuntimeError("PharmCAT container execution failed")

    if not out_path.is_file():
        # Some PharmCAT builds nest output; accept flat JSON in work dir.
        candidates = list(work.glob("**/pharmcat*.json"))
        if not candidates:
            raise RuntimeError("PharmCAT did not produce JSON output")
        out_path = candidates[0]

    payload = json.loads(out_path.read_text(encoding="utf-8"))
    return parse_pharmcat_report(payload, source_lab="pharmcat_docker", called_by=PgxPhenotypeSource.PHARMCAT)


def call_pharmcat(
    vcf_path: Path,
    *,
    use_recorded: bool = False,
    recorded_path: Optional[Path] = None,
    docker_runner: Optional[Callable[..., subprocess.CompletedProcess[str]]] = None,
) -> List[PgxPhenotype]:
    """Run PharmCAT via Docker or return a recorded report (CI / offline tests)."""
    if use_recorded:
        return load_recorded_pharmcat_report(recorded_path)
    return run_pharmcat_docker(vcf_path, runner=docker_runner)
