# SYNTHETIC MEDX workflow demo

**Not for clinical use.** Exercises persisted SQLite workflow APIs with fixture identities only on `/api/medx/workflow/demo/*`.

## Setup

```bash
pip install -r requirements-api.txt
export DEMO_DB="$(pwd)/data/medx_demo/workflow.sqlite3"
python3 scripts/medical/seed_medx_demo.py --db "$DEMO_DB" --reset
```

## Launch (isolated — no quad-engine subsystems)

```bash
python3 scripts/medical/run_medx_demo.py --db "$DEMO_DB" --port 8765
```

Open `http://127.0.0.1:8765/medx-demo/`.

### Clinician review demo sequence (browser)

1. Open the demo URL and confirm the **SYNTHETIC** banner and Patient Timeline load.
2. Click **Material amendment (M)** — this creates disagreeing specialist proposals in the review store.
3. Open **Clinician Review** (or press **V**) — two proposals should show `ready` with different interval recommendations.
4. Select a proposal, open cited passages, then **Correct & record review (X)**.
5. Click **Material amendment (M)** again — route status becomes `reconsideration` and the prior finding moves to `pending_review`.
6. Use **Refresh comparison (F)** if proposal state shows `stale_evidence` before accepting.

Change-brief persistence for the demo is stored beside the workflow DB (`medx_change_brief.sqlite3` in the same directory unless `MEDX_WORKFLOW_DB_PATH` is set).

Fixture headers (demo routes only):

- `X-Medx-Fixture-Actor`: `care-team-radiologist` or `care-team-coordinator`
- `X-Medx-Fixture-Token`: `medx-synthetic-fixture-v1`

## Shared S3M API server

Enable workflow and point at the same database, then use `/medx-demo/` static mount:

```bash
export S3M_MEDX_WORKFLOW_ENABLED=true
export S3M_MEDX_DEMO_DB="$DEMO_DB"
uvicorn src.api.server:app --host 127.0.0.1 --port 8000
```

## Tests

```bash
python3 -m pytest -q tests/medical/test_workflow_demo_sequence.py
python3 -m pytest -q tests/medical
```