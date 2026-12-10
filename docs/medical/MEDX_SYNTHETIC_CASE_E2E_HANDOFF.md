# MEDX demo06 authoritative synthetic case (E2E handoff)

**Case id:** `demo06-synthetic-case`  
**Patient binding:** `patient-demo-06` (Prompt 06 FHIR collection Bundle fixtures)

## Authoritative write path

```mermaid
flowchart LR
  FHIR["FHIR intake\nMedxIntakeStore\nimport_fhir_bundle_envelope"]
  Q["Handoff queue\nsynthetic_case_handoff\n(profile DB)"]
  PET["PET source revisions\nPatientEvidenceStore"]
  WF["Findings + reviews\nWorkflowRepository"]
  FU["Follow-up obligations\nFollowUpRepository"]
  CASE["Case ledger\nMedxCaseStore"]
  PER["Persistence mirror\nMedxPersistenceStore\n/workflow/ingest/fhir"]
  CB["Change Brief compat\nMedxWorkflowStore"]

  FHIR --> Q
  Q --> PET
  Q --> WF
  Q --> FU
  Q --> CASE
  Q --> PER
  Q --> CB
```

1. **Authoritative:** `POST /api/medx/workflow/synthetic-case/demo06/import/original|amended`  
   (fixtures under `fixtures/medical/fhir/demo06/`, same contract as `POST /api/medx/fhir/bundles/import`).
2. **FHIR intake store** (`S3M_MEDX_FHIR_INTAKE_DB`, default `data/medical/medx_fhir_intake.db`) commits bundle + workflow rows (`route_import_workflow`).
3. **Handoff jobs** (profile DB migration v4) fan out idempotently to downstream stores — no dual authoritative writes.
4. **Read APIs** use each store’s native service; `GET .../state` correlates via `synthetic_case_identifier_map`.

Legacy compatibility surfaces (projections only):

| Surface | Store | Role |
|---------|--------|------|
| `POST /api/medx/workflow/ingest/fhir` | `MedxPersistenceStore` | Delivery mirror from same bundle (`persistence_delivery` consumer) |
| `GET /api/medx/workflow/patients/{id}/changes` | `MedxWorkflowStore` | Comparator change brief (`change_brief_compat` consumer) |
| `POST /api/medx/fhir/intake/demo06` | In-memory intake reset | Independent demo; not the authoritative E2E path |
| Legacy SQLite demo (`S3M_MEDX_DEMO_DB`) | `medx_follow_up_task` | UI fixture; not used by demo06 E2E |

## Record ownership

| Record | Owning store | Stable id |
|--------|--------------|-----------|
| Source revision (FHIR) | `MedxIntakeStore.stored_resources` | immutable revision key |
| Source revision (PET) | `source_revisions` | UUID revision_id |
| Finding + citation | `finding_revisions` + `finding_evidence_edges` | `finding-demo06-pulm-nodule` |
| Clinician review | `clinician_reviews` | per commit |
| Follow-up obligation | `follow_up` SQLite | logical `(patient, finding, policy)` |
| Impact (amendment) | `follow_up` impacts | `impact-demo06-amend-001` |
| Case checkpoint | `medx_checkpoint` | `pre_amendment_closed_obligation` |
| Identifier map | `synthetic_case_identifier_map` | scoped roles per store |

Migration **v4** seeds legacy synthetic finding id map (`finding-followup-nodule-001` → `finding-demo06-pulm-nodule`) so prior review references remain discoverable.

## Demo API sequence

| Step | Route |
|------|--------|
| Reset | `POST /api/medx/workflow/synthetic-case/demo06/reset` |
| Import original | `POST .../import/original` |
| Cited finding | `GET .../finding` |
| Clinician review | `POST .../reviews?expected_revision_id=` |
| Close obligation | `POST .../follow-up/close` |
| Pre-amendment checkpoint | `POST .../checkpoints/pre-amendment` |
| Import amendment | `POST .../import/amended` |
| Inbox + brief | `GET .../inbox`, `GET .../change-brief` |
| Historical replay | `GET .../history/{checkpoint_id}` |
| Drain handoff | `POST .../handoff/process-pending` |

Auth: workflow fixture headers (`X-Medx-Fixture-Actor`, `X-Medx-Fixture-Token`).

## Verification

```bash
cd S3M-Core
export PYTHONPATH=.

# Authoritative demo06 route sequence
python3 -m pytest tests/medical/test_synthetic_case_e2e.py -q

# Cross-feature checkpoint (FHIR → PET → snapshot → specialist → review → forecast → amendment → replay)
python3 -m pytest tests/medical/test_medx_cross_feature_verification.py -q
PYTHONPATH=. python3 scripts/medical/run_medx_verification_checkpoint.py --baseline

# Full MEDX suite
python3 -m pytest tests/medical/ -q
```

### Recorded checkout (verification run)

| Item | Value |
|------|--------|
| Reviewed reference (producer snapshot design) | `db7ab5cd72eac9304340dfe474f337250ea4d058` |
| Integration HEAD (this checkpoint) | `ce29dba49bd5b745468d39d53af350690e26c0ee` at authoring time |

Measured on authoring VM: **181 passed** in `tests/medical/`; verification CLI **Overall: PASS** with default isolated temp DBs.

### Cross-feature API

| Step | Route |
|------|--------|
| Run full checkpoint | `POST /api/medx/workflow/synthetic-case/demo06/verification/run` |

Server-backed producer snapshots use `register_trusted_snapshot` on `MEDX_DB_PATH` with revision keys from the `persistence_delivery` handoff consumer (`bundle_validation=intake` for demo06-shaped bundles).

### Extension points

| Future capability | Hook |
|-------------------|------|
| **Genomics reinterpretation** | Add PET `source_revisions` via handoff consumer; map `logical_role=genomic_revision` in `synthetic_case_identifier_map`; issue forecasts with `revision_cause=new_evidence`. |
| **Patient-submitted artifacts** | New FHIR intake envelope + handoff consumer; reuse `import_envelope` and snapshot issuance from persistence revision keys. |
| **Research / cohort exports** | Read-only grants on `MedxViewerGrants` and forecast `granted_binding_ids`; never widen workflow writes beyond `synthetic_case` handoff queue. |

### Features still on standalone fixtures (not authoritative demo06 path)

- `POST /api/medx/fhir/intake/demo06` — in-memory intake reset
- `POST /api/medx/workflow/seed-demo` — workflow seed without FHIR handoff queue
- `scripts/medical/medx_forecast_demo.py` — `patient-synthetic-forecast-001` rehearsal patient
- `S3M_MEDX_DEMO_DB` personal baseline demo observations (workflow timeline UI)

## Environment overrides (tests / local)

| Variable | Purpose |
|----------|---------|
| `S3M_MEDX_PROFILE_DB` | PET + workflow findings + handoff queue |
| `S3M_MEDX_FHIR_INTAKE_DB` | FHIR intake |
| `S3M_MEDX_FOLLOW_UP_DB` | Clinician obligations |
| `S3M_MEDX_CASE_DB` | Case ledger + checkpoints |
| `MEDX_DB_PATH` | Persistence mirror |
| `MEDX_WORKFLOW_DB_PATH` | Change brief compat |