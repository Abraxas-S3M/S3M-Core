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

# Shared API server (documented entry)
uvicorn src.api.server:app --host 0.0.0.0 --port 8000
# Legacy: GET /api/medx/patient360/demo
# Workflow (flag on): POST /api/medx/workflow/ingest/fhir, GET /api/medx/workflow/brief
```

## Persistence

- SQLite WAL at `MEDX_DB_PATH` (default `data/medx_workflow.db`)
- Schema version **2** with migration from v1 `deliveries` only
- Reopen: new `MedxPersistenceStore` path reconnects after restart

## S3M specialist producer contract

- Module: `src/medical/handoff/specialist_producer.py` (`CONTRACT_VERSION = s3m.medx.specialist_producer.v1`)
- Deterministic fixture: `src/medical/handoff/producer_fixture.py`
- `admitted` vs `inference_allowed`: enforced via `src/medical/admission.py` (manifest alone does not authorize execution)
- API: `POST /api/medx/workflow/producer/submit`, `POST /api/medx/workflow/producer/fixture`

## Next S3M integration point

Route validated producer payloads into specialist arbitration (`src/medical/handoff/`) once S3M Core emits signed producer bundles — no MedGemma weights required for routing tests.