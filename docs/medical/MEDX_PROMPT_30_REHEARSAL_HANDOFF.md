# MEDX Prompt 30 — batch rehearsal handoff

**Verified main:** `b6797485cefc7101e6306dfbcaf317c782da024b` (merge of PR #520, pilot rehearsal Prompts 21–29)  
**Producer snapshot design reference:** `db7ab5cd72eac9304340dfe474f337250ea4d058`  
**Status:** Engineering staging — synthetic only; not clinically validated.

## What Prompt 30 adds

Prompt 30 closes the pilot rehearsal arc (21–29) and establishes a **single reproducible baseline** for the next prompt batch (31–40 documented in `MEDX_PROMPT_31_40_DEPENDENCY_MAP.md`, reused through 42–50).

| Deliverable | Location |
|-------------|----------|
| Dependency map (features → code → tests) | `docs/medical/MEDX_PROMPT_31_40_DEPENDENCY_MAP.md` |
| Batch baseline runner | `scripts/medical/run_medx_verification_checkpoint.py --baseline` |
| Baseline library | `src/medical/synthetic_case/baseline.py` |
| Pytest gate | `tests/medical/test_medx_batch_baseline.py` |

## Authoritative synthetic case (demo06)

Patient `patient-demo-06`, tenant `synthetic-tenant-a`, case `demo06-synthetic-case`.

Normal entry points:

1. `POST /api/medx/workflow/synthetic-case/demo06/reset`
2. `POST .../import/original` → handoff drain → cited finding
3. `POST .../reviews?expected_revision_id=` → evidence-linked review
4. `POST .../follow-up/close` → obligation closed
5. `POST .../checkpoints/pre-amendment`
6. `POST .../import/amended` → **one obligation reopens**; prior closure in `prior_closure_snapshots`
7. `GET .../history/{checkpoint_id}` → pre-amendment review reconstructable

Service-layer equivalent: `MedxCrossFeatureVerification` in `src/medical/synthetic_case/verification.py`.

## Baseline command (use for Prompts 42–50)

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.

PYTHONPATH=. python3 scripts/medical/run_medx_verification_checkpoint.py --baseline
# machine-readable:
PYTHONPATH=. python3 scripts/medical/run_medx_verification_checkpoint.py --baseline --json

PYTHONPATH=. python3 -m pytest tests/medical/test_medx_batch_baseline.py tests/medical/test_medx_cross_feature_verification.py tests/medical/test_synthetic_case_e2e.py -q
```

## Recorded run (2026-12-10)

| Item | Value |
|------|--------|
| HEAD | `b6797485cefc7101e6306dfbcaf317c782da024b` |
| `demo06_original.envelope.json` sha256 | `0c13428be977c9c109164105b4a06b35e94d5115ce1d47616d55369cdb3e321d` |
| `demo06_amended.envelope.json` sha256 | `77dff1f6d8ce6465b0145539c4f63a79344be803f5baa8449412b2f032070837` |
| Cross-feature steps | 13/13 PASS |
| Isolation (`S3M_MEDX_API_ENABLED`, `S3M_MEDX_WORKFLOW_ENABLED`, demo routes) | PASS |
| Full `tests/medical` | 322 passed (after `requirements-api.txt` + `pytest` + `httpx`) |

## Isolation guarantees checked by baseline

- `S3M_MEDX_API_ENABLED=false` → `/api/medx/status` → **503**
- `S3M_MEDX_WORKFLOW_ENABLED=false` → `/api/medx/workflow/status` → **503**
- `POST /api/medx/workflow/demo/seed-demo` on **shared** `src.api.server:app` → **404**
- Same route on `create_medx_demo_app()` with fixture headers → **200**

## Active MEDX branches (remote, at handoff)

| Branch | Notes |
|--------|--------|
| `cursor/medx-pilot-rehearsal-e325` | Merged as verified main |
| `cursor/medx-cross-feature-verification-8d49` | Superseded on main (#516) |
| `cursor/medx-workflow-baseline-cdd5` | No commits ahead of main |
| `feature/s3m-medx-phase1` | Planning lineage |

## Downstream

See **`MEDX_PROMPT_31_40_DEPENDENCY_MAP.md`** for per-feature status (verified / fixture-only / missing) and which later prompts depend on gaps.