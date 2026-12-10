# MEDX FHIR hospital staging rehearsal (local synthetic)

## Purpose

Exercise the **authorized FHIR collection Bundle intake** (`src/medical/fhir/intake.py`) against a **local fixture simulator** before any hospital or Medplum endpoint is admitted. No live credentials or real patient data are used.

## Configuration

| File | Role |
|------|------|
| `configs/medical/medx_fhir_backend.yaml` | Primary backend designation and bundle intake contract |
| `configs/medical/medx_fhir_staging_local.yaml` | MEDX-local pilot profile, connector policies, fixture address |
| `configs/medical/fhir_sites/*.contract.yaml` | Versioned per-site integration contracts (see `MEDX_FHIR_STAGING_SITE_CONTRACT.md`) |

### Pilot profile highlights

- **Tenant / site:** `tenant-medx-local-pilot`, `site-synthetic-hospital-01`
- **Isolated DB paths:** under `data/medical/pilot/` (intake, checkpoint, PET profile)
- **Trusted source:** `urn:medx:fixture:hospital-sim-local-01` must match fixture catalog
- **Cursor:** opaque catalog token; empty cursor starts at first page
- **Retry / timeout:** bounded in `connector.retry` and `connector.timeout`

Future hospital endpoints remain **disabled** under `future_hospital_endpoint` until a separate security review.

## Operator setup

```bash
export S3M_MEDX_API_ENABLED=1
export S3M_MEDX_FHIR_FIXTURE_TOKEN=medx-local-fixture-rehearsal-v1
# Optional: pin pilot SQLite paths (or rely on medx_fhir_staging_local.yaml via API sync)
export S3M_MEDX_FHIR_INTAKE_DB=data/medical/pilot/medx_fhir_intake.db
export S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB=data/medical/pilot/medx_fhir_staging_checkpoint.db
export S3M_MEDX_PROFILE_DB=data/medical/pilot/medx_patient_profile.db
```

### Run site preflight then paginated fixture pull

```bash
python3 scripts/medical/medx_fhir_staging_preflight.py
pytest tests/medical/test_fhir_staging_connector.py tests/medical/test_fhir_staging_site_contract.py -q
```

Via API (when MEDX API is running):

- `GET /api/medx/fhir/staging/status` — queue depth, stage, last sync, failed batches (no PHI)
- `POST /api/medx/fhir/staging/sync?resume=true` — bounded read-only pull

### Optional HTTP fixture listener

```python
from src.medical.fhir.fixture_service import LocalFixtureFhirService, start_fixture_http_server
svc = LocalFixtureFhirService.from_config()
start_fixture_http_server(svc, port=18765)
```

Set `fixture_service.mode: http` in the pilot YAML to point the connector at `base_url`.

## Recovery commands

| Situation | Action |
|-----------|--------|
| Failed page (simulated 503) | Fix source / clear `simulation.fail_page_ids`; `POST .../staging/sync?resume=true` |
| Process restart mid-run | Resume sync; committed pages are skipped via checkpoint |
| Source digest mismatch | `python scripts/medical/medx_fhir_fixture_replay.py --page-id page-demo06-original --compare-digest` |
| Reset rehearsal state | Remove pilot SQLite files and re-run sync |
| Connector disabled | Set `connector.enabled: true` and `operational_status` ≠ `disabled` |

## Operator rehearsal (one simulated hospital)

Site `site-synthetic-hospital-01` exposes unified status via:

- `GET /api/medx/fhir/staging/status` — connector queue + `operator_site` measurements
- `GET /api/medx/fhir/staging/operator/status` — blocked stage, available actions, last verified checkpoint
- `POST /api/medx/fhir/staging/operator/run-scenarios` — local failure battery (synthetic only)

CLI (exact injection/recovery commands emitted in JSON):

```bash
export PYTHONPATH=.
export S3M_MEDX_API_ENABLED=1 S3M_MEDX_WORKFLOW_ENABLED=true
python3 scripts/medical/medx_staging_operator_rehearsal.py baseline --fresh
python3 scripts/medical/medx_staging_operator_rehearsal.py run --write-scorecard
python3 scripts/medical/medx_staging_operator_rehearsal.py status
```

Observable site states: `healthy_site`, `paused_connector`, `growing_backlog`, `delayed_projection`, `compatibility_failure`.

Per-site measurements (aggregate counts, bounded error codes): `source_freshness_seconds`, `staging_queue_age_seconds`, `handoff_queue_age_seconds`, `failed_deliveries`, `downstream_projection_lag_jobs`.

Failure scenarios exercised: source unavailable, duplicate pages, restart after intake before task creation, database restore, schema mismatch on upgrade, delayed delivery to simulated receiver, upgrade from representative synthetic store, feature-flag effect on MEDX workflow.

Rehearsal failures surface in `data/medx_pilot_rehearsal/<run-id>/readiness_scorecard.json` under `staging_operator_rehearsal` when run with `--write-scorecard`.

## Validation before a hospital staging appointment

1. All `tests/medical/test_fhir_bundle_intake.py` and `test_fhir_staging_connector.py` pass.
2. `medx_fhir_backend.yaml` reviewed with clinical/security stakeholders; `execution_enabled` still false until approval.
3. Hospital OAuth client and base URL documented under `future_hospital_endpoint` with vault binding plan (no secrets in repo).
4. Trusted source identity and `source_adapter_id` mapping signed off per site.
5. Operator runbook rehearsed: status endpoint, resume sync, fixture replay, checkpoint DB backup.
6. Evidence bridge (`evidence_bridge.enabled`) reviewed for tenant isolation on pilot DB paths.

## Security notes

- Connector is **read-only**; intake remains the only commit path.
- Logs and observability carry **page_id / reason_code only** — not conclusions, tokens, or credentials.
- Fixture bearer is a **local rehearsal token**, not a hospital secret.