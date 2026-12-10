# MEDX synthetic hospital acceptance rehearsal (Prompts 41–50)

**Status:** Engineering staging — **synthetic integration rehearsal** only; not clinically validated; no hospital deployment.

## One launch command

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.
python3 scripts/medical/medx_pilot_rehearsal.py --run-id hospital-acceptance hospital-acceptance
```

Legacy pilot demonstrations (prompts 21–29) remain:

```bash
python3 scripts/medical/medx_pilot_rehearsal.py run --run-id local
```

## One automated verification command

```bash
PYTHONPATH=. python3 -m pytest -q \
  tests/medical/test_hospital_acceptance_rehearsal.py \
  tests/medical/test_hospital_acceptance_workbench_bridge.py \
  tests/medical/test_hospital_launch.py
```

## Demo URL (browser walkthrough)

```bash
PYTHONPATH=. python3 scripts/medical/run_medx_demo.py \
  --db data/medx_hospital_acceptance/hospital-acceptance/pet_workflow_stores/demo.sqlite3
```

Browser walkthrough (simulated EHR → hospital workbench):

1. Open **http://127.0.0.1:8765/medx-hospital-ehr/** and launch MEDX for encounter `enc-demo06-imaging-2026-02-18` (IdP: `dr.radiologist@hospital-sim.local` / `synthetic-radiologist`).
2. Workbench tabs resolve the same `patient-demo-06`, `finding-demo06-pulm-nodule`, and mapped follow-up obligation as `POST /api/medx/workflow/synthetic-case/demo06/*`.
3. Standalone fixture demo remains at **http://127.0.0.1:8765/medx-demo/**.

Headers for authoritative demo06 APIs: `X-Medx-Fixture-Actor: care-team-radiologist`, `X-Medx-Fixture-Token: medx-synthetic-fixture-v1`

## Artifact locations

| Artifact | Path |
|----------|------|
| Acceptance report (versioned JSON) | `data/medx_hospital_acceptance/hospital-acceptance/hospital_acceptance_record.json` |
| Silent-pilot adjudication | `data/medx_hospital_acceptance/hospital-acceptance/silent_pilot_results.json` |
| Operator runbook | `docs/medical/MEDX_HOSPITAL_ACCEPTANCE_RUNBOOK.md` |
| Site contracts | `fixtures/medical/hospital_acceptance/site_*_contract_v1.yaml` |

## Rehearsal sequence (authoritative PET path)

1. Load and verify **site alpha** and **site beta** contracts; confirm identical upstream MPI id `patient-demo-06`.
2. Authorize patient bindings per site (isolated SQLite).
3. **Simulated EHR launch** from alpha in encounter `outpatient-radiology-review`.
4. Run **demo06 PET workflow**: original import → clinician review → close obligation → checkpoint → amended import → obligation reopen → checkpoint replay.
5. Build **scoped clinician-reviewed export**; clinician **handoff** to beta → approval → receipt → idempotent retry.
6. **Revoke source grant** probes on current detail, historical replay, and export denial.
7. **Pause / restore** handoff processing mid-import (operator recovery).
8. **Silent-pilot** independent adjudication on frozen post-amendment case.

## Data flow

Authoritative writes remain `POST /api/medx/workflow/synthetic-case/demo06/*` via `SyntheticCaseService` (see `docs/medical/MEDX_SYNTHETIC_CASE_E2E_HANDOFF.md`).

## Real hospital pilot — still required

The acceptance record lists external approvals, live interfaces, and clinical validation evidence. This rehearsal does **not** substitute for:

- Institutional DUA / privacy review
- Production SMART on FHIR OAuth
- Licensed model clinical evaluation
- IRB or QI governance for multi-site handoff