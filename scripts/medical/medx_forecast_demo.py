#!/usr/bin/env python3
"""Integrated MEDX forecast ledger demo — PET checkpoints, issuance, outcomes, cohort metrics."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.forecast.fixtures import PATIENT_FORECAST_DEMO, TENANT_FORECAST_DEMO, seed_forecast_demo_patient
from src.medical.forecast.models import OutcomeLinkageState
from src.medical.forecast.service import MedxForecastService
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService, get_patient_evidence_service, get_profile_store
from src.medical.pet.store import PatientEvidenceStore


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX synthetic forecast ledger demo.")
    parser.add_argument("--db", default=os.environ.get("S3M_MEDX_PROFILE_DB", "data/medx_forecast_demo.db"))
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args()

    db = Path(args.db)
    if args.fresh:
        db.unlink(missing_ok=True)

    os.environ["S3M_MEDX_PROFILE_DB"] = str(db.resolve())
    get_profile_store.cache_clear()
    get_patient_evidence_service.cache_clear()

    store = PatientEvidenceStore(db)
    evidence = PatientEvidenceService(store)
    principal = MedxPrincipal(
        tenant_id=TENANT_FORECAST_DEMO,
        actor_id="demo-clinician",
        allowed_patient_ids=frozenset({PATIENT_FORECAST_DEMO}),
    )
    seed = seed_forecast_demo_patient(evidence, principal)
    svc = MedxForecastService(evidence)
    cp_a, cp_b = seed["checkpoints"][1], seed["checkpoints"][2]
    f1 = svc.issue_forecast(principal, patient_id=PATIENT_FORECAST_DEMO, evidence_checkpoint_commit_seq=cp_a)
    f2 = svc.issue_forecast(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        evidence_checkpoint_commit_seq=cp_b,
        force_reissue=True,
    )
    svc.link_outcome(
        principal,
        forecast_id=f1["forecast"]["forecast_id"],
        linkage_state=OutcomeLinkageState.OBSERVED,
        observed_hba1c=7.4,
    )
    comparison = svc.clinician_demo_comparison(
        principal,
        patient_id=PATIENT_FORECAST_DEMO,
        forecast_ids=[f1["forecast"]["forecast_id"], f2["forecast"]["forecast_id"]],
    )
    cohort = svc.cohort_evaluation(principal)
    report = {
        "seed": seed,
        "forecasts": [f1["forecast"], f2["forecast"]],
        "comparison": comparison,
        "cohort_evaluation": cohort,
        "db": str(db),
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())