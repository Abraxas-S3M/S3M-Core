# MEDX continuous integration

MEDX PR checks live in [`.github/workflows/medx-ci.yml`](../../.github/workflows/medx-ci.yml). The root
[`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) still runs the specialist routing offline eval
and the broader security-core slice; MEDX module wiring and regression tests are isolated in `medx-ci`.

## Pull request (required before model inference)

On pull requests that touch MEDX paths, GitHub Actions runs:

- `medx-tests`: `pytest tests/medical -q -m "not slow and not browser"` with `PYTHONPATH=.` (default medical suite, target under three minutes)
- `medx-browser`: installs `pytest-playwright`, runs `python -m playwright install --with-deps chromium`, then `pytest tests/medical/browser -m browser` (MG-05 admin panel, MG-07 provenance chip, care-episode acceptance)
- `ruff check` on Python files under `src/medical` changed in the PR (full-tree ruff is
  incremental — expand to `ruff check src/medical` once legacy findings are cleared)

Browser acceptance lives under `tests/medical/browser/` and uses the `browser` marker (see `pytest.ini`).
Slow staging release batteries and hospital integration rehearsals use the `slow` marker and are **not** part of the default PR job.

### Repository settings (human operator)

1. In GitHub **Settings → Branches → Branch protection rules** for `main`, add **`medx-tests`** and **`medx-browser`** (job names from `medx-ci.yml`) as **required** status checks before merge.
2. Enable a **merge queue** for `main` so MEDX and security jobs re-run on the queued merge commit.

Without marking both MEDX jobs required, wiring or browser acceptance can drift while other CI stays green.

## Nightly

The scheduled `medx-slow` job runs `pytest tests/medical -q -m "slow"` (staging exercise battery, Playwright
care-episode acceptance, full hospital acceptance rehearsal, cross-feature verification, and related cases).

## Local parity

```bash
PYTHONPATH=. pytest tests/medical -q -m "not slow and not browser" --durations=25
PYTHONPATH=. pytest tests/medical/browser -q -m browser
PYTHONPATH=. pytest tests/medical/test_wiring_audit.py -q
ruff check src/medical
```

Full nightly slice:

```bash
PYTHONPATH=. pytest tests/medical -q -m "slow"
```