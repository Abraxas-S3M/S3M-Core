# MEDX synthetic pilot rehearsal (Prompts 21–29)

**Status:** Engineering staging — synthetic data only; not clinically validated; no hospital deployment.

## Scope map

| Prompt | Deliverable |
|--------|-------------|
| 21 | Isolated stores under `data/medx_pilot_rehearsal/<run-id>/` |
| 22 | Clinician track: demo06 FHIR import, review, amendment, obligation reopen, checkpoint replay, evidence arbitration |
| 23 | Patient companion fixture thread |
| 24 | Two-site research aggregates with suppression metadata |
| 25 | Genomic curator release → mandatory new review |
| 26 | Resilience battery (duplicate delivery, restart, migration recovery, interrupted sync, stale review, revoked grants, site isolation) |
| 27 | `readiness_scorecard.json` |
| 28 | This walkthrough |
| 29 | Hospital pilot gaps in scorecard |

## Launch and reset (isolated stores)

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.

# Print env + create store directory (optional --fresh wipe)
python3 scripts/medical/medx_pilot_rehearsal.py launch-env --run-id local --fresh

# Full rehearsal + resilience + scorecard (exit 1 if resilience fails)
python3 scripts/medical/medx_pilot_rehearsal.py run --run-id local

# Reset only
python3 scripts/medical/medx_pilot_rehearsal.py reset --run-id local

# Replay last checkpoint JSON
python3 scripts/medical/medx_pilot_rehearsal.py replay-checkpoint --run-id local
```

Integrated API server (workflow flags on):

```bash
export S3M_MEDX_WORKFLOW_ENABLED=true S3M_MEDX_API_ENABLED=true
export S3M_MEDX_PILOT_DB_DIR=data/medx_pilot_rehearsal/local
# plus per-store paths from launch-env JSON
uvicorn src.api.server:app --host 127.0.0.1 --port 8000
```

Demo UI (specialist route-decision panel):

```bash
PYTHONPATH=. python3 scripts/medical/run_medx_demo.py --db data/medx_pilot_rehearsal/local/demo.sqlite3
# http://127.0.0.1:8765/medx-demo/
```

Headers for pilot API routes: `X-Medx-Fixture-Actor: demo-clinician`, `X-Medx-Fixture-Token: medx-synthetic-fixture-v1`

## Reviewer walkthrough — three tracks + genetics

### Clinician track

1. `POST /api/medx/workflow/pilot/reset` then `POST .../pilot/run` **or** step through `synthetic-case/demo06/*`.
2. Import original report → cited finding → clinician review → close follow-up obligation.
3. Record pre-amendment checkpoint → import amended report → inbox obligation **reopens**.
4. `GET .../synthetic-case/demo06/history/{checkpoint_id}` reconstructs pre-amendment review state.
5. Evidence-linked specialist proposals: arbitration fixture registers disagreeing producers (`draft_comparisons` in run output).

### Patient track

1. Fixture `fixtures/medical/pilot/patient_companion_seed.json`.
2. Patient requests update → synthetic response captured → coordinator review → `follow_up_status: reviewed`.

### Research track

1. Fixtures `research_aggregate_site_alpha.json` / `_beta.json`.
2. Compare coverage/suppression → reproduce reviewed digest for site alpha → beta view is site-isolated.

### Genetics (separate step)

1. Load `genomic_variant_v1.json` (approved).
2. Apply `genomic_variant_v2_curator_release.json` → `review_required_reason: curator_release_reclassified_variant`.

## Tests

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical
PYTHONPATH=. python3 -m pytest -q tests/medical/test_pilot_rehearsal.py
```

## Prompt 30 handoff (batch baseline)

After pilot Prompts 21–29, use **`docs/medical/MEDX_PROMPT_30_REHEARSAL_HANDOFF.md`** and:

```bash
PYTHONPATH=. python3 scripts/medical/run_medx_verification_checkpoint.py --baseline
```

## Hospital pilot gaps

See `data/medx_pilot_rehearsal/<run-id>/readiness_scorecard.json` → `known_gaps_hospital_pilot` (PHI intake, licensed models, SMART companion, live genomics feeds, IRB multi-site governance).