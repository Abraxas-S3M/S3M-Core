"""Lab vs PharmCAT precedence and review tasks."""

from __future__ import annotations

import json
from pathlib import Path

from src.medical.pgx.merge import merge_phenotypes
from src.medical.pgx.models import PgxPhenotype, PgxPhenotypeSource
from src.medical.pgx.pharmcat_adapter import load_recorded_pharmcat_report
from src.medical.pgx.lab_observation import parse_genomics_observation

_REPO = Path(__file__).resolve().parents[3]
_LAB_OBS = _REPO / "fixtures" / "medical" / "pgx" / "lab_genomics_observation_cyp2c19.json"


def test_lab_precedence_creates_review_when_pharmcat_disagrees() -> None:
    pharmcat = load_recorded_pharmcat_report()
    lab_obs = json.loads(_LAB_OBS.read_text(encoding="utf-8"))
    lab_row = parse_genomics_observation(lab_obs)
    assert lab_row is not None
    lab = [lab_row]
    cyp_pharm = [p for p in pharmcat if p.gene == "CYP2C19"]
    other_pharm = [p for p in pharmcat if p.gene != "CYP2C19"]
    resolved, reviews = merge_phenotypes(
        patient_ref="synthetic-pgx-001",
        lab=lab,
        pharmcat=cyp_pharm + other_pharm,
    )
    cyp = next(p for p in resolved if p.gene == "CYP2C19")
    assert cyp.called_by == PgxPhenotypeSource.LAB
    assert cyp.phenotype == "normal_metabolizer"
    assert reviews
    assert reviews[0].gene == "CYP2C19"
    assert reviews[0].pharmcat_phenotype == "intermediate_metabolizer"
