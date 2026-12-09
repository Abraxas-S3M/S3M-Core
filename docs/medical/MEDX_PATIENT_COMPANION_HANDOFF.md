# MEDX Patient Companion (synthetic local)

**Branch:** `cursor/medx-patient-companion-bf06`  
**Scope:** Offline synthetic demo — server-bound patient grants, PET-linked patient-reported evidence.

## Identity boundary

| Actor | Fixture header | Grants |
|-------|----------------|--------|
| `synthetic-patient-demo` | `X-Medx-Fixture-Actor` + `X-Medx-Fixture-Token: medx-synthetic-fixture-v1` | `medx:patient-contribute` only; **no** wildcard `patient_grants` |
| `demo-clinician` | same token | unchanged workflow grants + `medx.patient_companion` source |

Verified patient binding row (`medx_verified_patient_binding`) is written on `POST /api/medx/workflow/demo/seed`. Companion routes **never** authorize from `patient_id` in the JSON body.

Binding id (demo): `medx-companion-demo-binding-v1`.

## API endpoints (prefix `/api/medx/workflow/patient-companion/demo`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| GET | `/session` | patient fixture | Bound `patient_id`, `binding_id`, capabilities |
| GET | `/contributions` | patient fixture | Recent entries for bound patient |
| GET | `/contributions/{contribution_id}` | patient fixture | Revision history + reviews |
| POST | `/contributions` | patient fixture | Submit symptom diary, home measurement, or correction (`client_request_id` idempotent) |
| GET | `/clinician/contributions?patient_id=` | clinician fixture + `medx:review` | Care-team list (grant-checked) |
| POST | `/clinician/revisions/{revision_id}/review` | clinician fixture | Explicit review; optional `verify_for_calculation` |

Clinician timeline: `GET /api/medx/workflow/demo/timeline` includes `patient_companion_entries`.

## Contribution types (v1)

1. `symptom_diary` — label, severity 0–10, notes  
2. `home_measurement` — LOINC `4548-4`, value, unit (`%` or `mmol/mol`), device label  
3. `correction` — targets prior `contribution_id`, note; optional corrected measurement  

Captured: `occurred_at`, `submitted_at`, `stated_source`, device label, units (measurements).

## PET / baseline behavior

- Home measurements upsert `pet_observation_revision` with `source_id=medx.patient_companion`, `meta.patient_reported=true`, `evidence_role` = `patient_submission` or `device_measurement`.
- `reconcile_observations` excludes `patient_reported` rows until `meta.clinician_verified` (review with `verify_for_calculation=true`).
- Clinic vs patient value mismatch in the same month returns `discrepancies` on submit — does **not** overwrite clinic observations.

## Demo UI

```bash
export S3M_MEDX_API_ENABLED=true S3M_MEDX_WORKFLOW_ENABLED=true
python3 -m uvicorn src.medical.workflow.demo_app:create_medx_demo_app --factory --port 8765
# Seed: POST /api/medx/workflow/demo/seed (clinician fixture headers)
# Patient UI: http://127.0.0.1:8765/medx-patient-demo/
# Clinician UI: http://127.0.0.1:8765/medx-demo/
```

Fixture headers (both surfaces):

```http
X-Medx-Fixture-Actor: synthetic-patient-demo | demo-clinician
X-Medx-Fixture-Token: medx-synthetic-fixture-v1
```

## Tests

```bash
python3 -m pytest tests/medical/test_patient_companion.py -q
```

Scenarios covered: idempotent `client_request_id`, browser `patient_id` ignored, unsupported unit (422), late/discrepant home reading, correction history, baseline exclusion until review, patient blocked from clinician list on foreign `patient_id`, source grant revocation on PET detail, timeline visibility.

**Last run:** 9 passed (`test_patient_companion.py`); full `tests/medical` run on branch (see CI).