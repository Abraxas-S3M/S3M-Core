# MEDX synthetic checkpoint (Prompts 01–09)

**Status:** Engineering staging — synthetic data only; not clinically validated.

## Commands

```bash
# Unit + integration tests
PYTHONPATH=. python3 -m pytest -q tests/medical

# Specialist routing offline eval (synthetic fixtures, no model weights)
PYTHONPATH=. python3 scripts/medical/run_medx_specialist_routing_eval.py --report reports/medx_specialist_routing_eval.json

# Reset local SQLite workflow state
PYTHONPATH=. python3 scripts/medical/medx_db_reset.py --fresh  # use --unlink on existing file
PYTHONPATH=. python3 scripts/medical/medx_db_reset.py --db data/medx_workflow.db

# End-to-end demo (FHIR intake + deterministic producer fixture)
export S3M_MEDX_WORKFLOW_ENABLED=true
export MEDX_DB_PATH=data/medx_workflow.db
PYTHONPATH=. python3 scripts/medical/medx_synthetic_demo.py --fresh --seed 42

# Shared API server (persistent workflow; JWT / scope file auth)
export S3M_MEDX_WORKFLOW_ENABLED=true
uvicorn src.api.server:app --host 0.0.0.0 --port 8000
# Legacy: GET /api/medx/patient360/demo
# Workflow: POST /api/medx/workflow/ingest/fhir, GET /api/medx/workflow/brief, findings, follow-up

# Isolated synthetic demo (fixture headers + mutation controls)
uvicorn src.medical.workflow.demo_app:create_medx_demo_app --factory --host 0.0.0.0 --port 8001
# Demo: /api/medx/workflow/demo/*, /demo/seed-demo, /demo/producer/fixture
```

## Persistence

- SQLite WAL at `MEDX_DB_PATH` (default `data/medx_workflow.db`)
- Schema version **3** with migrations from v1 `deliveries` (see `src/medical/persistence/migrations.py`)
- Reopen: new `MedxPersistenceStore` path reconnects after restart

## S3M specialist producer contract

- Module: `src/medical/handoff/specialist_producer.py`
  - v1: `s3m.medx.specialist_producer.v1` (legacy envelope; cannot materialize findings)
  - v2: `s3m.medx.specialist_producer.v2` (server-issued `evidence_snapshot_id` required)
- Snapshot issuance: `src/medical/handoff/evidence_snapshot.py`
- Server boundary validation: `src/medical/handoff/producer_validation.py`
- Deterministic fixture: `src/medical/handoff/producer_fixture.py` (`s3m.fixture.*` identity)
- `admitted` vs `inference_allowed`: enforced via `src/medical/admission.py` (manifest alone does not authorize execution)
- API:
  - `POST /api/medx/workflow/producer/evidence-snapshot`
  - `POST /api/medx/workflow/producer/submit`
  - `POST /api/medx/workflow/producer/fixture`
- Handoff detail: `docs/medical/PRODUCER_EVIDENCE_SNAPSHOT_HANDOFF.md`

## Next S3M integration point

Route validated producer payloads into specialist arbitration (`src/medical/handoff/`) once S3M Core emits signed producer bundles — no MedGemma weights required for routing tests.