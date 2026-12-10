# MEDX site terminology and unit mapping (FHIR staging connector)

**Status:** Synthetic engineering staging only — not clinically validated.

## Purpose

Versioned **terminology and unit mapping** for the MEDX FHIR site connector preserves immutable upstream codes, namespaces, labels, values, units, and methods while emitting explicit **derived representations** tied to a **mapping release**. Comparability for cross-site reconciliation reuses:

- Intake projection normalizer (`src/medical/fhir/normalize.py`)
- Evidence Twin quantity comparison (`src/medical/evidence_twin/quantities.py`)
- Personal Baseline policies (`configs/medical/medx_personal_baseline_*.yaml`)

## Mapping contract

| Artifact | Location |
|----------|----------|
| Registry fixture | `configs/medical/medx_site_terminology_mappings_v1.yaml` |
| Contract version | `medx_site_terminology_v1` |
| Simulated sites | `site-synthetic-hospital-01` (`medplum_synthetic_staging`), `site-synthetic-hospital-02` (`hospital_sim_site_beta`) |
| Lab local code | `SITE-LAB-CREAT-01` → LOINC `2160-0` |
| Imaging category | `SITE-RAD-CT-CHEST` → LOINC `24627-2` (CT Chest) |
| Mapping releases | `site-term-2026.01.1` (active bootstrap), `site-term-2026.02.1` (approved correction) |

Derived field states: `mapped`, `unmapped`, `ambiguous`, `incompatible_units`, `incompatible_method`, `incompatible_code_system`, `missing_value`.

Each derived row stores `mapping_release_id`, `rule_id`, verification metadata, and a pointer to the preserved intake `revision_key`.

## Affected services

| Component | Role |
|-----------|------|
| `src/medical/fhir/intake.py` | Optional post-commit terminology derivation (`bundle_intake.terminology_mapping.enabled`) |
| `src/medical/fhir/terminology/` | Mapper, store, dry-run comparator, activation, operator view |
| `src/medical/fhir/staging_connector.py` | Unchanged read path; imports benefit when terminology flag enabled |
| `src/medical/pet/personal_baseline.py` | Recompute on approved activation scope |
| `src/api/medical_routes.py` | Catalog, dry-run, operator-view endpoints |

## Operator / clinician API

```bash
export S3M_MEDX_API_ENABLED=1
# GET  /api/medx/fhir/terminology/catalog
# POST /api/medx/fhir/terminology/releases/{release_id}/dry-run?patient_id=...
# GET  /api/medx/fhir/terminology/derived/{derived_id}/operator-view
```

Operator view distinguishes **`corrected_source`** vs **`mapping_rule_change`** when explaining normalized value shifts.

## Activation and change impact

1. Register releases: `SiteTerminologyMappingService.bootstrap_registry()`
2. Dry-run candidate release — reports newly / ceased comparability and baseline / forecast / research stubs
3. `approve_activation` on synthetic profile `medx_local_pilot` reprocesses scoped patients through Personal Baseline engine
4. Prior baselines preserved in `terminology_preserved_computation` keyed by `mapping_release_id` + `content_hash` (exact replay)

## Acceptance

```bash
cd /agent/repos/S3M-Core
PYTHONPATH=. python3 scripts/medical/medx_terminology_acceptance.py
PYTHONPATH=. python3 -m pytest tests/medical/test_site_terminology_mapping.py -q
```

### Scenarios covered (pytest)

| Scenario | Expectation |
|----------|-------------|
| Missing mapping | `unmapped` |
| Conflicting code system | `unmapped` (no rule match) |
| Incompatible units / method | explicit incompatible status |
| Rounding boundary | deterministic `rounding_decimals` |
| Two-site imaging category | both map to `24627-2` |
| Cross-site comparability | not comparable on v1 wrong beta units; comparable on v2 |
| Trend shift + replay | median changes after correction; preserved v1 hash replays exactly |
| Dry-run | impact rows for baselines / forecast / research stubs |
| Approved activation | scoped baseline recompute |
| Repeated activation | latest activation wins (`rowid` ordering) |
| Late mapping update | v2 derived rows ingest after v1 baseline |
| Ambiguous duplicate rules | `ambiguous` |

**Registry SHA-256:** `SiteTerminologyMappingService.bootstrap_registry()` → `registry_digest_sha256` on each release.