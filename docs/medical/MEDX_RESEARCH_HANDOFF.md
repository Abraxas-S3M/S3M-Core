# MEDX federated research handoff (Prompt 27)

**Branch:** `cursor/federated-research-demo-ebcf`  
**Status:** Synthetic two-site rehearsal only — not clinically validated.

## Approved cohort definitions (Prompt 26 registry)

Registry file: `configs/medical/federated_research_cohorts_v1.yaml`

| Cohort | Revision | Approved template |
|--------|----------|---------------------|
| `synthetic_cohort_imaging_followup_v1` | `2026-01` | `Q_FOLLOWUP_OUTCOME_RATE_V1` |

Approved dimensions for the demonstration: `cohort_revision`, `outcome_definition_version`.

## Architecture

```text
Coordinator (coordinator.db)
  │ run_id + bounded parameters
  ├─► site-alpha (site-alpha.db) — grant + synthetic cohort rows
  └─► site-bravo (site-bravo.db) — separate grant + dataset

Site boundary: authorization, local execution, release policy
Coordinator: validated aggregate envelopes only (schema federated_site_aggregate_v1)
```

## Aggregate envelope (`federated_site_aggregate_v1`)

| Field | Purpose |
|-------|---------|
| `site_id` | Participating site |
| `approved_cohort_id` / `approved_cohort_revision` | Bounded cohort version |
| `outcome_definition_version` | Outcome-definition compatibility |
| `data_checkpoint` | Site dataset checkpoint label |
| `compatibility` | `combination_group`, combinable flag, incompatibility reason |
| `coverage` | Eligible/observed coverage; `denominator_comparable` |
| `status` | `completed`, `suppressed`, `incomplete`, `unavailable`, `authorization_denied` |
| `aggregates` | Policy-permitted counts/means only |
| `provenance` | Template, release policy, grant, execution time |

Forbidden at coordinator: `patient_id`, row records, excerpts, batch/diagnostic logs.

## Permitted aggregates and combination

Template `Q_FOLLOWUP_OUTCOME_RATE_V1` may return:

- `eligible_count`
- `observed_outcome_count`
- `mean_days_to_followup` (weighted by eligible count when pooling)

**Combine** only when all sites report `status=completed`, matching `outcome_definition_version`, matching `combination_group`, and `denominator_comparable=true`. Otherwise leave site rows separate (`combined_withheld_reason` documents why).

## Release policy

Config: `configs/medical/federated_research_release_policy_v1.yaml`

- `k_anonymity_min_cell: 5` — withhold count aggregates below k.
- `max_equivalent_queries_per_run: 3` — further equivalent template+dimension queries return `suppressed` (blocks refining a withheld cell).
- Coordinator summaries never pool suppressed/partial/unavailable sites.

**Limits:** Policy applies to API/export envelopes only; a hostile site operator could leak row-level data outside this module. Repeated queries with distinct fingerprints are not rate-limited in this demo.

## Commands

```bash
cd /agent/repos/S3M-Core
python3 -m pytest tests/medical/test_federated_research.py -q
python3 scripts/medical/medx_federated_research_demo.py --api-probe \
  --json-out data/federated_research_handoff/measured_results.json
```

API (requires `S3M_MEDX_API_ENABLED=true`):

```bash
curl -s -X POST http://127.0.0.1:8000/api/medx/research/federated/demo/reset
# POST /api/medx/research/federated/runs
# POST /api/medx/research/federated/runs/{run_id}/sites/site-alpha/dispatch
# GET  /api/medx/research/federated/runs/{run_id}/summary
# GET  /api/medx/research/federated/runs/{run_id}/audit
```

## Measured results

Populated by `scripts/medical/medx_federated_research_demo.py` into `data/federated_research_handoff/measured_results.json` when the demo script runs in CI or locally. Key scenarios:

| Scenario | Expected status / behavior |
|----------|----------------------------|
| Primary two-site | Both `completed`; `combined_permitted=true`; eligible 23, observed 15 |
| Suppressed site | `suppressed`; empty `aggregates` |
| Unavailable site | `unavailable` |
| Incompatible outcome | Bravo incomplete; `combined_permitted=false` |
| Partial completion | `incomplete` |
| Failed authorization | `authorization_denied` |
| Repeated equivalent queries | Fourth execution `suppressed` (budget) |
| Coordinator restart | `idempotent_replay=true`; aggregates unchanged |
| API audit | `envelope_violations=[]` |

### Local verification (2026-12-09, this VM)

```bash
python3 -m pytest tests/medical/test_federated_research.py -q   # 5 passed
python3 scripts/medical/medx_federated_research_demo.py --api-probe
```

Measured primary run: alpha `completed` (eligible 12, observed 8), bravo `completed` (eligible 11, observed 7), `combined_permitted=true`, pooled eligible **23**, observed **15**. Coordinator audit `envelope_violations=[]` for all exercised runs. Full JSON: `data/federated_research_handoff/measured_results.json`.