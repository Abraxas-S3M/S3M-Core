# MEDX forecast ledger handoff

**Branch:** `cursor/medx-forecast-ledger-7180`  
**Status:** Synthetic rehearsal only — simulated outcome, no clinical recommendations

## Scope

First immutable **forecast ledger** on the persistent **Patient Evidence Twin** (`S3M_MEDX_PROFILE_DB`), with:

- Authorized evidence snapshots (checkpoint commit + digest)
- Specialist forecast policy (`configs/medical/forecast_policy_v1.yaml`)
- Personal baseline service (`src/medical/forecast/baseline.py`)
- Deterministic synthetic predictor (`medx.synthetic_deterministic_predictor` @ `1.0.0`)
- Outcome linkage (observed / not_yet_due / follow_up_incomplete / inapplicable)
- Cohort Brier evaluation excluding unresolved horizons
- Clinician demo comparison view (two forecasts, same synthetic case)

**Schema:** PET `schema_meta.version` **5** — tables `authorized_evidence_snapshots`, `medx_personal_baselines`, `medx_forecast_ledger`, `medx_forecast_outcomes`, `medx_forecast_outcome_evaluations`.

## Synthetic outcome (labeled)

| Field | Value |
|-------|--------|
| Forecast target | `synthetic_simulated_hba1c_band_v1` |
| Outcome definition | `synthetic_outcome_hba1c_above_reference_v1` |
| Horizon | 90 days (policy-fixed) |
| Cohort | `synthetic_cohort_medx_forecast_demo_v1` |

Scores are for **evaluation provenance only** — no thresholds, actions, or clinical recommendations are emitted.

## API (`/api/medx/forecast`)

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/issue` | Issue forecast at `evidence_checkpoint_commit_seq` |
| POST | `/outcome` | Link outcome state to `forecast_id` |
| GET | `/patients/{patient_id}/history` | Immutable forecast chain |
| GET | `/cohort/evaluation` | Denominators + Brier (resolved only) |
| GET | `/demo/comparison` | JSON diff for two forecasts |
| GET | `/demo/view` | HTML clinician demo |
| POST | `/demo/seed` | Seed PET HbA1c checkpoints |

Principal headers (same as PET): `X-Medx-Tenant-Id`, `X-Medx-Actor-Id`, `X-Medx-Patient-Scope`.

## Launch commands

```bash
cd /agent/repos/S3M-Core

# Forecast ledger unit tests
python3 -m pytest tests/medical/test_forecast_ledger.py -q

# Full MEDX suite
python3 -m pytest tests/medical -q

# Integrated demo (PET seed → two forecasts → outcome → cohort metrics)
python3 scripts/medical/medx_forecast_demo.py --fresh
```

### Measured results (2026-12-09, this VM)

| Command | Result |
|---------|--------|
| `pytest tests/medical/test_forecast_ledger.py -q` | **10 passed** |
| `pytest tests/medical -q` | **133 passed** |
| `medx_forecast_demo.py --fresh` | Cohort Brier **0.241942** (1 eligible observation; 1 unresolved horizon excluded) |

## Behaviors verified in tests

- Look-ahead prevention (`as_of_commit` fencing)
- Repeated issuance idempotency
- Evidence-driven vs producer/policy/horizon revision causes
- Abstention on insufficient coverage
- Missing follow-up remains unresolved in cohort metrics
- Outcome correction preserves original evaluation rows
- Access revocation redacts forecast inputs
- Historical replay via explicit checkpoint commit

## Extension points

| Future capability | Hook |
|-------------------|------|
| **Genomic reinterpretation** | New `forecast_target` + producer; reuse `authorized_evidence_snapshots` and `revision_cause=new_evidence` when genotype revisions land in PET |
| **Validated outcome-specific prediction** | Replace `synthetic_deterministic_predict` with admitted specialist producer (`src/medical/handoff/specialist_producer.py`); keep ledger rows immutable and add `producer_version` revisions |
| **Policy tiers** | Additional YAML under `configs/medical/`; bump `policy_version` on ledger rows |
| **Personal baseline** | Extend `compute_personal_baseline` feature families beyond HbA1c LOINC `4548-4` |

## Route constants

See `src/medical/workflow/handoff.py` — `FORECAST_*_ROUTE` identifiers for integrators.