# MEDX FHIR staging site integration contracts

## Purpose

Each hospital rehearsal site carries a **versioned integration contract** (`configs/medical/fhir_sites/*.contract.yaml`) that is evaluated separately from the **conformance evidence** stored in the staging checkpoint DB. Server **advertised** capabilities come from the fixture `capability.json`; **verified** capabilities are those evidenced by an authorized fixture page read during preflight.

## Simulated sites

| Site | Contract | Fixture catalog | Capability lane |
|------|----------|-----------------|-----------------|
| `site-synthetic-hospital-01` | `site-synthetic-hospital-01.contract.yaml` | `fixtures/medical/fhir/staging_rehearsal/catalog.json` | Patient, Observation, DiagnosticReport |
| `site-synthetic-hospital-02` | `site-synthetic-hospital-02.contract.yaml` | `fixtures/medical/fhir/staging_rehearsal_hospital_02/catalog.json` | Patient, Observation only |

Wire a site via `configs/medical/medx_fhir_staging_local.yaml`:

- `pilot.site_id`
- `site_integration_contract_path`
- `fixture_service.catalog_path`
- `trusted_source.source_id` (must match catalog + contract)

## Operator commands

### Preflight (read-only)

```bash
export PYTHONPATH=.
python3 scripts/medical/medx_fhir_staging_preflight.py
```

Optional: `--apply-pilot-paths` to pin SQLite paths; `--no-persist` to avoid writing `site_conformance` rows.

API (MEDX API enabled): `GET /api/medx/fhir/staging/preflight`

### Paginated sync (requires passing preflight)

```bash
PYTHONPATH=. python3 -m pytest tests/medical/test_fhir_staging_connector.py -q
```

Or `POST /api/medx/fhir/staging/sync?resume=true` after preflight passes.

## Conformance output (site 01, captured rehearsal)

Command:

`PYTHONPATH=. python3 scripts/medical/medx_fhir_staging_preflight.py --no-persist`

Summary: `status: passed`, `configured_contract_version: s3m.medx.fhir_site.v1:hospital-01:2025-12-10`, verified includes `interaction.read.DiagnosticReport` and `pagination.cursor_opaque`. Advertised-only items (for example `search.Patient._id`) remain **optional / unverified** until exercised.

## Test results (exact)

Command:

`PYTHONPATH=. python3 -m pytest tests/medical/test_fhir_staging_connector.py tests/medical/test_fhir_staging_site_contract.py -q`

Result:

```
19 passed, 2 warnings in 1.26s
```

## Remediation and blocking

- **Required capability not verified** → `paginated_sync` blocked; remediation lists missing capability ids and tells the operator to fix the contract or hospital configuration.
- **Contract review pending** (profile disappearance, pagination contract change, contract version bump) → sync blocked; **last cursor** and committed intake rows are preserved until review completes and preflight passes again.
- **Committed intake** carries `staging_intake_receipt` with `configured_contract_version`, `verified_contract_version`, and `conformance_digest` (separate from the configured contract file version).

## Overlap workflow

`run_overlap_observation_workflow` exercises Patient + Observation only — the lane shared by both simulated sites once preflight passes `overlap_observation_intake`.