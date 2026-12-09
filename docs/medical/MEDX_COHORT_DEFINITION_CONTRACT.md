# MEDX cohort definition contract (v1)

Synthetic research cohorts align with the Phase 2 **Atlas3** integration tier (`clinical_research_ohdsi`) documented in `configs/medical/medx_upstream_audits.yaml`. Upstream WebAPI execution remains prohibited; this contract describes the **local adapter** (`src/medical/cohort/adapter.py`) and versioned definitions stored in `medx_cohort_definitions`.

## Separation from patient care

| Concern | Patient care (PET / workflow) | Research cohort |
|--------|--------------------------------|-----------------|
| Principal | `MedxPrincipal` with `allowed_patient_ids` | `MedxResearchPrincipal` with `study_identity_id` and `declared_study_purpose` |
| Permissions | Workflow capabilities (`medx:read`, etc.) | `ResearchDataPermission` (draft, review, execute, trial inspect) |
| Data leave site | Care routes under authorized snapshots | **Never** — aggregates only; `trial_inspection` is classification metadata |

Researcher chart grants in `src/medical/case/authz.py` remain narrower than clinician grants; cohort execution does not widen them.

## Definition fields (required)

Each version row stores:

- `study_purpose` — must match the executor’s declared study purpose
- `approved_event` — `{ concept_id, display }` index observation/event
- `inclusion_rules` / `exclusion_rules` — labeled DSL expressions
- `time_window` — bounded `{ start_offset_days, end_offset_days }` (policy max: `medx_cohort_policy_v1.yaml`)
- `required_data_completeness` — field names that must be present per case
- `outcome_definition` — structured outcome spec (binary field for synthetic demos)
- `permitted_aggregate_measures` — subset of allowlisted measures in the query
- `declarative_query` — dialect `medx_cohort_dsl_v1` only; **no SQL**

Metadata: `author_actor_id`, `reviewer_actor_id`, `approval_status`, `compatible_data_profile_version`, `contract_version` (`s3m.medx.cohort_definition.v1`).

## Approval lifecycle

```
draft → pending_review → approved
approved → retired | superseded (new version)
```

Superseded versions retain `superseded_by_version` so historical runs stay bound to immutable definition bodies (`body_json` canonical).

## Run binding

Every `medx_cohort_runs` row records:

- `definition_id` + `definition_version` (must be `approved`)
- `site_id` + `data_checkpoint_id` (must match committed synthetic snapshot)
- `compatible_data_profile_version` on the definition must match the site profile
- `trial_mode` — when true, exposes per-case eligibility reasons (no PHI payloads)

## Denominator and incomplete follow-up

- **Denominator**: cases passing index, completeness, inclusion/exclusion, and declarative query.
- **Incomplete follow-up**: eligible cases with `follow_up_complete=false` are counted in `incomplete_follow_up_count` separately; they remain in the denominator for aggregate counts in the synthetic policy demo.
- **Suppression**: counts below `suppression_threshold` (default 5) report `"suppressed"` per `medx_cohort_policy_v1.yaml`.

## Cross-site comparability

Synthetic sites `site-alpha` and `site-beta` (`src/medical/cohort/synthetic_datasets.py`) differ in OMOP index mapping and follow-up completeness. `check_cross_site_comparability()` must return `poolable: false` before treating results as comparable.

## Authorized snapshot alignment

Forecast and handoff flows use `authorized_evidence_snapshots` (`src/medical/forecast/repository.py`). Cohort runs use an analogous **site checkpoint** string (`data_checkpoint_id`) so reruns remain reproducible without importing patient payloads into the cohort store.

## Test coverage

`tests/medical/test_cohort_workflow.py` exercises:

- Unauthorized study creation (purpose mismatch)
- Unapproved execution
- Unsupported query / SQL rejection
- Unbounded window rejection
- Late corrections via supersession
- Temporal cutoff
- Compiler determinism
- Incompatible data profiles
- Cross-site non-poolability
- Denominator vs incomplete follow-up reporting
- Retirement and retained definition history
- Trial vs production aggregate redaction

Run:

```bash
pytest tests/medical/test_cohort_workflow.py -q
```