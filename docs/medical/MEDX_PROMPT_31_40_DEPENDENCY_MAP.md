# MEDX Prompts 31–40 — dependency map

**Verified main:** `a5bda04612fe31a4fdc89942a59ac8ff81b599a7`  
**Baseline command:** `PYTHONPATH=. python3 scripts/medical/run_medx_verification_checkpoint.py --baseline`

Legend: **verified** = authoritative demo06 or production workflow path with tests; **fixture-only** = isolated demo app / scripts / in-memory routes; **missing** = gap register item or not implemented on main.

Prompt numbers 31–40 group engineering deliverables landed before Prompt 30's baseline freeze; they are not separate git tags.

---

## 1. Authoritative synthetic case (demo06)

| | |
|--|--|
| **Status** | **verified** |
| **Implementation** | `src/medical/synthetic_case/service.py` (`SyntheticCaseService`), handoff queue `src/medical/synthetic_case/handoff.py` |
| **API** | `src/api/medical_synthetic_case_routes.py` → `/api/medx/workflow/synthetic-case/demo06/*` |
| **Owning stores** | FHIR `MedxIntakeStore`, PET `PatientEvidenceStore`, findings `WorkflowRepository`, `FollowUpRepository`, `MedxCaseStore` |
| **Tests** | `tests/medical/test_synthetic_case_e2e.py`, `tests/medical/test_medx_cross_feature_verification.py`, `tests/medical/test_medx_batch_baseline.py` |
| **Depends on** | Prompt 06 FHIR fixtures, migration v4 identifier map |

---

## 2. FHIR fixture connector (hospital staging rehearsal)

| | |
|--|--|
| **Status** | **verified** (fixture simulator; no live hospital) |
| **Implementation** | `src/medical/fhir/staging_connector.py`, `src/medical/fhir/fixture_service.py` |
| **API** | `GET/POST /api/medx/fhir/staging/*` on `medical_routes.py` |
| **Config** | `configs/medical/medx_fhir_staging_local.yaml`, `medx_fhir_backend.yaml` |
| **Commands** | `pytest tests/medical/test_fhir_staging_connector.py`, `scripts/medical/medx_fhir_fixture_replay.py` |
| **Tests** | `tests/medical/test_fhir_staging_connector.py`, `tests/medical/test_fhir_bundle_intake.py` |
| **Later prompts blocked if missing** | Hospital SMART/OAuth staging (Prompt 45+), live Medplum pull |

**Fixture-only (not demo06 authoritative):** `POST /api/medx/fhir/intake/demo06` in-memory reset.

---

## 3. Versioned evidence (PET + server snapshots)

| | |
|--|--|
| **Status** | **verified** |
| **Implementation** | `src/medical/pet/service.py`, `src/medical/handoff/evidence_snapshot.py`, `src/medical/handoff/producer_validation.py` |
| **API** | `POST /api/medx/workflow/producer/evidence-snapshot`, demo06 `issue_trusted_evidence_snapshot` |
| **Tests** | `tests/medical/test_pet_reconciliation.py`, `tests/medical/test_producer_evidence_snapshot.py`, cross-feature step `issue_server_evidence_snapshot` |
| **Later prompts blocked if missing** | Licensed model producer path (Prompt 44+), genomics handoff consumer extensions |

---

## 4. Clinician workbench

| | |
|--|--|
| **Status** | **verified** hospital launch workbench reads authoritative demo06 (standalone `/medx-demo/` remains fixture UI) |
| **Implementation** | `src/medical/workflow/hospital_launch/`, static `src/medical/workflow/static/hospital/` |
| **Shared server** | Findings/reviews/follow-up via `medx_hospital_launch` principal; demo06 writes still `synthetic-case/demo06/*` |
| **Tests** | `tests/medical/test_multimodal_review.py`, `tests/medical/test_specialist_clinician_review.py`, `tests/medical/test_workflow_demo_sequence.py` (all use `create_medx_demo_app()`) |
| **Later prompts blocked if missing** | Unified clinician inbox UI wiring patient companion inline (Prompt 43) |

---

## 5. Patient exchange (companion + follow-up)

| | |
|--|--|
| **Status** | **verified** (API + persistence); companion **fixture UI** partial |
| **Implementation** | `src/medical/patient_companion/*`, pilot `src/medical/pilot/patient_companion.py` |
| **API** | `/api/medx/workflow/patient-companion/*` (server); `/api/medx/workflow/demo/patient-companion/*` (isolated) |
| **Tests** | `tests/medical/test_patient_companion.py`, `tests/medical/test_patient_companion_follow_up.py`, `tests/medical/test_pilot_rehearsal.py` (patient track) |
| **Later prompts blocked if missing** | SMART patient-facing app (Prompt 46+), hospital IAM |

---

## 6. Staging profile

| | |
|--|--|
| **Status** | **verified** (config + isolated pilot DB paths) |
| **Implementation** | `configs/medical/medx_fhir_staging_local.yaml` (`tenant-medx-local-pilot`, `site-synthetic-hospital-01`) |
| **API** | Staging status/sync under `/api/medx/fhir/staging/` |
| **Tests** | `tests/medical/test_fhir_staging_connector.py` |
| **Later prompts blocked if missing** | `future_hospital_endpoint` enablement (Prompt 47+) |

---

## 7. Shadow evaluation (offline specialist routing / arbitration)

| | |
|--|--|
| **Status** | **verified** (synthetic harness; no weight inference) |
| **Implementation** | `src/medical/handoff/eval_harness.py`, `src/medical/task_router/router.py` |
| **Command** | `PYTHONPATH=. python3 scripts/medical/run_medx_specialist_routing_eval.py` |
| **Tests** | `tests/medical/test_specialist_routing_eval.py`, pilot resilience `build_case_grant_revocation` |
| **Later prompts blocked if missing** | GPU shadow compare vs MedGemma (Prompt 48+; `S3M_MEDX_INFERENCE_ENABLED` still off) |

---

## Cross-cutting (Prompts 31–40 integration)

| Feature | Status | Path | Tests |
|---------|--------|------|-------|
| Pilot rehearsal (21–29) | verified | `src/medical/pilot/rehearsal.py`, `scripts/medical/medx_pilot_rehearsal.py` | `tests/medical/test_pilot_rehearsal.py` |
| Cross-feature checkpoint | verified | `MedxCrossFeatureVerification` | `test_medx_cross_feature_verification.py` |
| Forecast + personal baseline at checkpoint | verified | `src/medical/forecast/service.py`, `baseline.py` | cross-feature step + `test_forecast_ledger.py` |
| Genomic evidence foundation | verified | `src/medical/genomics/*` | `test_genomic_evidence.py` |
| Genomic reinterpretation watch | fixture-only demo UI | `demo_app` genomics routes | `test_genomic_reinterpretation_watch.py` |
| Research workspace + federated aggregates | verified (synthetic) | `src/medical/research/*`, `federated_research/*` | `test_research_workspace.py`, `test_federated_research.py` |
| Cohort definition / approval | verified | `src/medical/cohort/*` | `test_cohort_workflow.py` |
| Historical replay (case ledger) | verified | `src/medical/case/*` | `test_historical_replay.py` |
| Evidence arbitration | verified | `src/medical/handoff/arbitration_service.py` | `test_evidence_arbitration.py` |

---

## Missing / hospital-gap items (not on main)

| Capability | Status | Blocks |
|------------|--------|--------|
| Live hospital FHIR OAuth + PHI intake | missing | Prompt 45+, hospital pilot |
| MedGemma / inference execution | missing (`admission.inference_enabled=false`) | Prompt 44–48 shadow vs model |
| OHIF / MONAI live DICOM | missing (SVG fixtures only) | Prompt 49 imaging pilot |
| Clinician demo inbox ↔ companion requests inline | partial (hospital workbench `patient-responses`; pilot thread still separate) | Prompt 43 full inbox UI |
| SMART on FHIR patient companion | missing | Prompt 46 |

Evidence: `src/medical/pilot/scorecard.py` → `known_gaps_hospital_pilot`.

---

## Dependency sketch (demo06 authoritative path)

```mermaid
flowchart TD
  A[POST demo06/import/original] --> B[MedxIntakeStore]
  B --> C[synthetic_case_handoff queue]
  C --> D[PET source_revisions]
  C --> E[workflow finding + edges]
  C --> F[follow_up obligation]
  C --> G[case ledger]
  C --> H[persistence_delivery mirror]
  E --> I[clinician review POST demo06/reviews]
  I --> J[close obligation]
  J --> K[pre-amendment checkpoint]
  K --> L[POST import/amended]
  L --> M[obligation reopen + prior_closure_snapshots]
  K --> N[GET history/checkpoint_id]
  D --> O[evidence snapshot + specialist route]
  O --> P[forecast at checkpoint commit]
```