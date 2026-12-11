#!/usr/bin/env python3
"""Load synthetic Synthea cohort bundles into operator Medplum staging (idempotent)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.medical.fhir.medplum_client import MedplumClientError, MedplumFhirClient, resolve_medplum_staging_settings
from src.medical.fhir.synthea_cohort import SYNTHEA_IDENTIFIER_SYSTEM, SyntheaCohortSpec, iter_cohort_bundles, write_cohort_artifacts


def _load_patient(client: MedplumFhirClient, patient: Dict[str, Any], *, cohort_index: int) -> str:
    search = f"identifier={SYNTHEA_IDENTIFIER_SYSTEM}|{patient['identifier'][0]['value']}"
    resp = client.conditional_create(patient, search=search)
    if resp.status in (200, 201):
        try:
            body = resp.json()
            if isinstance(body, dict) and body.get("id"):
                return str(body["id"])
        except Exception:  # noqa: BLE001 — operator script surfaces HTTP status only
            pass
        return str(patient.get("id") or "")
    if resp.status == 412:
        return str(patient.get("id") or "")
    raise MedplumClientError(f"patient_load_failed_{resp.status}", status=resp.status)


def _load_bundle_resources(client: MedplumFhirClient, bundle: Dict[str, Any]) -> Dict[str, Any]:
    stats = {"patients": 0, "observations": 0, "skipped": 0, "errors": 0}
    patient_resource = None
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "Patient":
            patient_resource = res
            break
    if not patient_resource:
        stats["errors"] += 1
        return stats
    idx_val = str((patient_resource.get("identifier") or [{}])[0].get("value") or "0:0")
    cohort_index = int(idx_val.split(":")[-1]) if ":" in idx_val else 0
    patient_id = _load_patient(client, patient_resource, cohort_index=cohort_index)
    stats["patients"] += 1
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if not isinstance(res, dict) or res.get("resourceType") != "Observation":
            continue
        res = dict(res)
        res["subject"] = {"reference": f"Patient/{patient_id}"}
        search = f"_id={res.get('id')}"
        resp = client.conditional_create(res, search=search)
        if resp.status in (200, 201, 412):
            stats["observations"] += 1
        else:
            stats["errors"] += 1
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Idempotent synthetic cohort load into Medplum staging.")
    parser.add_argument("--generate", action="store_true", help="Regenerate cohort JSON before load")
    parser.add_argument("--dry-run", action="store_true", help="Validate artifacts without HTTP load")
    args = parser.parse_args()
    spec = SyntheaCohortSpec.from_config()
    if args.generate or not spec.output_dir.is_dir():
        write_cohort_artifacts(spec)
    if args.dry_run:
        print(json.dumps({"status": "dry_run", "population": spec.population, "dir": str(spec.output_dir)}, indent=2))
        return 0
    try:
        settings = resolve_medplum_staging_settings()
        client = MedplumFhirClient.from_settings(settings)
        client.authenticate()
    except MedplumClientError as exc:
        print(json.dumps({"error": exc.code}, indent=2))
        return 2
    totals: Dict[str, int] = {"patients": 0, "observations": 0, "skipped": 0, "errors": 0}
    for _pid, bundle in iter_cohort_bundles(spec):
        row = _load_bundle_resources(client, bundle)
        for key in totals:
            totals[key] += int(row.get(key, 0))
    print(json.dumps({"status": "ok", "totals": totals}, indent=2))
    return 0 if totals["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())