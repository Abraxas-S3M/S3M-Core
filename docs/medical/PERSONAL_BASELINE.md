# Patient Evidence Twin — Personal Baseline (synthetic)

**Status:** Engineering / synthetic evaluation only — not for clinical use.

## Purpose

The Personal Baseline service computes **deterministic descriptive statistics** (median, interquartile range, observation count, recent change) for a versioned numeric Observation series reconciled across authorized sources. It is the first PET longitudinal feature: **no inference**, checkpoint-aware, and fully reproducible from stored source revisions and analysis policy version.

Default synthetic series: **LOINC 4548-4 (HbA1c)** in `%`.

## Analysis policy

Policy file: `configs/medical/medx_personal_baseline_policy.yaml`

| Field | HbA1c policy value |
|-------|-------------------|
| `policy_version` | `personal_baseline_hba1c_v1` |
| Compatible codes | `4548-4` |
| Compatible units | `%` |
| Minimum eligible count | 3 |
| Minimum time span | 90 days |
| Maximum staleness | 180 days since last effective time |
| Late result grace | 14 days receipt lag |

Every derived result records `policy_version` and the exact `source_revisions` (source id + revision id + revision number) used at compute time.

## HTTP endpoints

Base path: `/api/medx/workflow` (requires `S3M_MEDX_WORKFLOW_ENABLED=true` and workflow principal).

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/patients/{patient_id}/personal-baseline` | Compute at `checkpoint_at` (ISO8601 query, default now), persist snapshot, return stats + chart + exclusions. |
| `GET` | `/patients/{patient_id}/personal-baseline/replay/{content_hash}` | Return a previously stored snapshot by `content_hash` (historical replay). |
| `GET` | `/patients/{patient_id}/observations/{revision_id}` | Open evidence behind a chart point; enforces source grants. |

Demo fixture routes (`X-Medx-Fixture-*` headers):

| Method | Path |
|--------|------|
| `GET` | `/api/medx/workflow/demo/personal-baseline` |
| `GET` | `/api/medx/workflow/demo/observations/{revision_id}` |
| `GET` | `/api/medx/workflow/demo/timeline` — includes `personal_baselines[]` with chart payload |

## Reconciliation rules (summary)

- Latest `source_revision_number` per `observation_key`.
- Exclude `entered-in-error`, `withdrawn`, post-checkpoint receipts, and sources denied by principal grants.
- Deduplicate same-source and cross-feed duplicates (deterministic source ordering).
- Incompatible units → abstain with reason `incompatible_units:…`.
- Method/device changes split segments; combined stats when units remain comparable.

## Persistence

SQLite tables on the MEDX demo DB (`pet_observation_revision`, `pet_baseline_snapshot`, `pet_timeline_baseline`). Snapshots are unique on `(patient_id, measurement_code, checkpoint_at, policy_version, content_hash)` so prior baselines remain replayable after corrections.

## Change explanation

When a new snapshot differs from the latest stored snapshot, `change_explanation` lists exact observation revisions added, removed, or value-corrected, including median delta. `change_brief_hint.reuse_change_brief` is true when those deltas would affect a reviewed longitudinal finding.

## Tests

```bash
pytest tests/medical/test_personal_baseline.py -q
```

Scenarios covered: adequate coverage, sparse input, incompatible units, device/method split, late result, value correction (before/after median + explanation), withdrawn + duplicate exclusions, revoked source grant, historical replay, timeline integration, workflow API route, deterministic hash stability.

## Demo UI

After `POST /api/medx/workflow/demo/seed`, the Patient Timeline view renders an accessible SVG HbA1c chart with median reference line and per-point **Evidence** buttons that load authorized observation JSON.