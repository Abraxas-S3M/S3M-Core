# MEDX hospital-context launch (synthetic local)

**Status:** Engineering rehearsal — simulated EHR + local IdP; not SMART-certified; no live hospital writes.

## SMART App Launch subset simulated

Verified against [SMART App Launch v2.2](https://hl7.org/fhir/smart-app-launch/app-launch.html) and [scopes / launch context](https://hl7.org/fhir/smart-app-launch/scopes-and-launch-context.html).

| SMART surface | Simulated? | MEDX behavior |
|---------------|------------|---------------|
| EHR launch `iss` + `launch` query params | Yes | `/medx-hospital-workbench/launch/callback?iss=&launch=` |
| Authorization request with `launch` scope echo | Yes | `POST .../authorize` with `launch` body field |
| `launch/patient` + `launch/encounter` context | Yes | Server-resolved `patient_id` + `encounter_id` in session (browser hints ignored) |
| OAuth2 authorization `code` | Yes | One-time `authorization_code`; exchanged via `POST .../session/exchange` |
| Token response `patient` / `encounter` | Yes (session JSON) | `GET .../session` after HttpOnly cookie established |
| Refresh tokens, asymmetric client auth, PKCE | **No** | Local rehearsal only |
| FHIR `metadata` discovery | **No** | Static issuer `https://ehr.sim.local/fhir` in grants file |
| Standalone launch | **No** | EHR-initiated flow only (standalone fixture UI remains at `/medx-demo/`) |

## Prompt 43 / 45 bindings

| Artifact | Path |
|----------|------|
| Verified source → patient mapping | `configs/medical/medx_hospital_source_patient_mapping_v1.yaml` |
| Clinician site grants + encounter catalog | `configs/medical/medx_hospital_launch_grants_v1.yaml` |
| Local IdP users (synthetic passwords) | `configs/medical/medx_hospital_idp_users.json` |

Launch fails closed when mapping, site, encounter, or grants disagree. Hospital flow performs **no** FHIR writes.

## Identity boundary

- **IdP cookie** `medx_hospital_idp` — simulated hospital login.
- **Workbench cookie** `medx_hospital_session` — MEDX principal via `medx_hospital_launch` auth source.
- Query parameters such as `patient_id` on workbench APIs are **ignored**; active patient comes from the verified session only.
- Authorization codes and launch handles are redacted from audit payloads (`src/medical/workflow/hospital_launch/audit.py`).

## Launch commands

```bash
export S3M_MEDX_API_ENABLED=true S3M_MEDX_WORKFLOW_ENABLED=true
export S3M_MEDX_PROFILE_DB="$(pwd)/data/medx_hospital_rehearsal/profile.db"
export S3M_MEDX_FHIR_INTAKE_DB="$(pwd)/data/medx_hospital_rehearsal/fhir.db"
export S3M_MEDX_FOLLOW_UP_DB="$(pwd)/data/medx_hospital_rehearsal/follow_up.db"
export S3M_MEDX_CASE_DB="$(pwd)/data/medx_hospital_rehearsal/case.db"
export MEDX_DB_PATH="$(pwd)/data/medx_hospital_rehearsal/persistence.db"
export MEDX_WORKFLOW_DB_PATH="$(pwd)/data/medx_hospital_rehearsal/workflow.sqlite3"
export S3M_MEDX_DEMO_DB="$MEDX_WORKFLOW_DB_PATH"

python3 scripts/medical/seed_medx_demo.py --db "$S3M_MEDX_DEMO_DB" --reset
# Seed demo06 amended case for pulmonary nodule passage:
curl -s -X POST -H "X-Medx-Fixture-Actor: care-team-radiologist" \
  -H "X-Medx-Fixture-Token: medx-synthetic-fixture-v1" \
  http://127.0.0.1:8765/api/medx/workflow/synthetic-case/demo06/reset
# … import original → review → close → checkpoint → import amended (see test_hospital_launch.py)

python3 scripts/medical/run_medx_demo.py --db "$S3M_MEDX_DEMO_DB" --port 8765
```

Browser:

- Simulated EHR: `http://127.0.0.1:8765/medx-hospital-ehr/`
- Hospital workbench: `http://127.0.0.1:8765/medx-hospital-workbench/`
- Standalone fixture demo: `http://127.0.0.1:8765/medx-demo/`

## API routes (`/api/medx/workflow/hospital-launch/demo`)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/status` | Capability summary |
| POST | `/idp/login` | Local IdP (sets IdP cookie) |
| POST | `/ehr/launch` | Mint SMART `launch` id from encounter context |
| POST | `/authorize` | Authorization code (no token in URL) |
| POST | `/session/exchange` | HttpOnly workbench session cookie |
| GET | `/session` | Active site, encounter, patient, mapping |
| POST | `/session/switch-encounter` | Authorized context switch |
| GET | `/workbench/home` | Workbench shell metadata |
| GET | `/workbench/timeline` | Timeline for session patient |
| GET | `/workbench/follow-up` | Follow-up obligations |
| GET | `/workbench/amended-report` | Cited passage + PET source revision for demo06 amended imaging |
| GET | `/workbench/case-correlation` | Demo06 fixture digests, obligation id map, principal grants |
| GET | `/workbench/follow-up/obligations/{obligation_id}` | Open mapped obligation by stable id (fail closed on mismatch) |
| GET | `/workbench/patient-responses` | Integrated patient companion contributions for session patient |

## Tests

```bash
PYTHONPATH=. python3 -m pytest tests/medical/test_hospital_launch.py -q
```

Scenarios: happy path + amended passage, missing encounter, revoked clinician, replayed code, expired session, encounter switch, wrong site, standalone `/medx-demo/` preserved.