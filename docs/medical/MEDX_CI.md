# MEDX continuous integration

MEDX PR checks live in [`.github/workflows/medx-ci.yml`](../../.github/workflows/medx-ci.yml). The root
[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) still runs the specialist routing offline eval
and the broader security-core slice; MEDX module wiring and regression tests are isolated in `medx-ci`.

## Pull request (required before model inference)

On pull requests that touch MEDX paths, GitHub Actions runs:

- `pytest tests/medical -q -m "not slow"` with `PYTHONPATH=.` (default medical suite, target under three minutes)
- `ruff check` on Python files under `src/medical` changed in the PR (full-tree ruff is
  incremental — expand to `ruff check src/medical` once legacy findings are cleared)

Slow staging release batteries, browser acceptance, and hospital integration rehearsals are behind the
`slow` marker (see `pytest.ini`) and are **not** part of the PR job.

### Repository settings (human operator)

1. In GitHub **Settings → Branches → Branch protection rules** for `main`, add the check
   **`medx-tests`** (job name from `medx-ci.yml`) as a **required** status check before merge.
2. Enable a **merge queue** for `main` so MEDX and security jobs re-run on the queued merge commit.

Without marking `medx-tests` required, MEDX wiring can drift while other CI stays green.

## Nightly

The scheduled `medx-slow` job runs `pytest tests/medical -q -m "slow"` (staging exercise battery, Playwright
care-episode acceptance, full hospital acceptance rehearsal, cross-feature verification, and related cases).

## Local parity

```bash
PYTHONPATH=. pytest tests/medical -q -m "not slow" --durations=25
PYTHONPATH=. pytest tests/medical/test_wiring_audit.py -q
ruff check src/medical
```

Full nightly slice:

```bash
PYTHONPATH=. pytest tests/medical -q -m "slow"
```