# MEDX research workspace (synthetic aggregate studies)

**Module:** `medx.research_workspace.v1`  
**Status:** Engineering demo — non-identifying synthetic aggregates only; not for clinical or operational decisions.

## Purpose

Versioned study runs for authorized research workflows reuse:

- **Research-purpose authorization** (Prompt 26): `medx_research_purpose_grant` binds `study_purpose`, cohort version, policy, expiry, and export permission.
- **Cohort approvals** (Prompt 26): versioned `medx_cohort_approval` rows with criteria digests.
- **Federated aggregate records** (Prompt 27): site-scoped count cells in `medx_federated_aggregate` with checkpoints and digests.

Supported workflows:

1. `cohort_completeness_assessment`
2. `aggregate_forecast_performance_evaluation`

Clinical forecast ledger routes and clinician workflow APIs are unchanged.

## Executable workflow

```bash
cd /agent/repos/S3M-Core
export S3M_MEDX_API_ENABLED=true
python3 scripts/medical/medx_research_demo.py
python3 -m pytest tests/medical/test_research_workspace.py -q
```

### HTTP (synthetic demo tenant)

1. `POST /api/medx/research/demo/seed` — load grants, cohort approval, federated aggregates.
2. `POST /api/medx/research/runs` — create **draft** manifest (`study_approval_id`, optional `site_versions`).
3. `POST /api/medx/research/runs/{run_id}/execute` — validate inputs, compute metrics, optional interrupt/resume.
4. `POST /api/medx/research/runs/{run_id}/review` — **reviewed** state; records reviewer on manifest.
5. `GET /api/medx/research/runs/compare?left_run_id=&right_run_id=` — JSON comparison with completeness metrics listed before headline deltas.
6. `GET /api/medx/research/workspace/compare?...` — local HTML reviewer view.
7. `GET /api/medx/research/runs/{run_id}/reproduce` — resolve manifest inputs and re-run analysis.
8. `GET /api/medx/research/runs/{run_id}/export` — versioned export when `export_allowed` on the grant.

Headers: `tenant_id`, `actor_id`, `role=researcher|auditor|medx_demo`.

## Run manifest schema (`medx.research_run_manifest.v1`)

| Field | Description |
|-------|-------------|
| `study_purpose` | Authorized workflow id |
| `study_approval_id` | Active grant reference |
| `approved_cohort_version` / `cohort_approval_id` | Approved cohort lineage |
| `input_aggregates[]` | `aggregate_id`, `version`, `digest`, `site_id` |
| `site_participation[]` | Site checkpoint participation |
| `data_checkpoints[]` | Federated checkpoint ids |
| `analysis_code_version` | Pinned workflow bundle |
| `metric_definitions_version` | Metric dictionary id |
| `policy_version` | Research policy in force |
| `parameters` | Workflow parameters (e.g. `min_sites`) |
| `software_environment` | Python, module, repo sha |
| `initiated_by` / `reviewed_by` | Actor accountability |
| `prior_run_id` / `input_change_summary` | Supersession lineage |

## Run states

| State | Meaning |
|-------|---------|
| `draft` | Manifest created; analysis not finalized |
| `validation_failed` | Approval, digest, code, policy, or shape check failed |
| `reviewed` | Immutable reviewed result for auditors |
| `superseded` | Prior reviewed run preserved; replaced by a new run |
| `withdrawn` | Run pulled from active comparison |

Site input corrections create a **new** run with `prior_run_id`; the prior **reviewed** row is marked **superseded**, not overwritten.

Interrupted runs set `interrupted=true` and issue a `resume_token`; execute again with the token to finalize safely.

## Output schema (per run)

```json
{
  "numerical_output": { "eligible_total": 275, "observed_total": 199 },
  "metrics": [
    {
      "metric_id": "cohort_outcome_completeness_rate",
      "headline_value": 0.723636,
      "numerator": 199,
      "denominator": 275,
      "completion_state": "partial_follow_up",
      "missing_data_limitation": "..."
    }
  ],
  "shape_valid": true,
  "validation_errors": []
}
```

Policy suppression clears `headline_value` on export for restricted metrics.

## Reproducibility check

Reproduction succeeds only when:

1. Study approval is present and not expired.
2. Each manifest aggregate `(id, version, site_id)` resolves and **digest** matches stored cells.
3. Cohort approval version exists.
4. Workflow output passes **shape validation**.

Failures return `validation_errors[]` with codes such as `expired_study_approval`, `input_version_unavailable`, `policy_mismatch`, `code_version_mismatch`, `digest_mismatch`, `shape_validation_failed`.

## Data store

Default path: `data/medx_demo/research_workspace.sqlite3`  
Override: `MEDX_RESEARCH_DB_PATH`