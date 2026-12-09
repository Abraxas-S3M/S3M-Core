# MEDX genomic evidence foundation (synthetic germline)

Recording and review only: fictional variant identifiers and local JSON fixtures. No external genomics APIs.

## Domain location

Implementation lives under `src/medical/genomic/`, alongside other MEDX healthcare modules (`src/medical/fhir/`, `src/medical/pet/`). Workflow HTTP routes are on `/api/medx/workflow/patients/{patient_id}/genomic/*` in `src/api/medical_workflow_routes.py`.

Integration descriptors for oncology genomics (`cbioportal`, `civic_v2` in `src/medical/integrations/catalog.py`) remain contract-only; this feature does not execute them.

## Fixture format (`medx.synthetic_germline_report.v1`)

Each file in `fixtures/medical/genomic/*.json` is one synthetic laboratory delivery:

| Field | Meaning |
|-------|---------|
| `patient_id`, `source_id`, `source_namespace` | Patient Evidence Twin–style binding |
| `report_id`, `upstream_version` | Immutable revision identity per lab namespace |
| `predecessor_upstream_version`, `amended` | Corrected report chain without rewriting clinician reviews on prior revisions |
| `learned_at` | When MEDX recorded clinical effective knowledge (timeline / historical replay) |
| `original_report_text` | Verbatim report body (citation source) |
| `variant.reported_variant_id` | Lab-printed fictional id |
| `variant.reference_assembly`, `variant.transcript_id` | Reference context when supplied; use `unreported` in fixtures to exercise unresolved matching |
| `lab_interpretation` | **Laboratory** classification, summary, and `citations` (unicode codepoint spans) |
| `limitations` | Stated limitations as a separate field |
| `fhir_binding` | Optional link to FHIR intake contract (`DiagnosticReport` upstream id + namespace) |

Assertion layers stored separately:

- `lab_interpretation` — source laboratory (immutable per revision; conflicting director dissents are extra rows on the same revision)
- `clinician_review` — internal review via API (never overwrites lab text)
- `external_evidence` — reserved enum for future specialist producers

## Variant identity matching

Deterministic key (`src/medical/genomic/matching.py`):

`namespace | REPORTED_VARIANT_ID | REFERENCE_ASSEMBLY | TRANSCRIPT_ID`

Missing namespace, variant id, assembly, or transcript → `genomic_unresolved_variant` with explicit `missing_fields`. Different namespaces with the same printed id are **not** merged (conflicting classifications remain separate source assertions).

## Authorization

Server-derived `MedxWorkflowPrincipal` only:

- Capability `medx:genomic_review` (see `MedxCapability.GENOMIC_REVIEW`)
- Purpose query param/default: `review_germline_laboratory_evidence` (also `audit_trail` where noted in `configs/medical/medx_task_router.yaml`)
- Source grant must include the report `source_id` (fixture actors `genomic-reviewer`, `genomic-reviewer-revoked` in `src/medical/workflow/fixture_registry.py`)

Grants apply at read time to timeline, report cards, exports, audit summaries, and derived counts.

## HTTP routes

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/medx/workflow/patients/{patient_id}/genomic/timeline` | Grant-filtered timeline; optional `learned_before` |
| `GET` | `/api/medx/workflow/patients/{patient_id}/genomic/reports/{revision_id}` | Source-linked report card; optional `as_of_learned_at` |
| `GET` | `/api/medx/workflow/patients/{patient_id}/genomic/audit-summary` | Counts + unresolved entries |
| `GET` | `/api/medx/workflow/patients/{patient_id}/genomic/export` | Grant-filtered export bundle |
| `POST` | `/api/medx/workflow/patients/{patient_id}/genomic/intake` | Intake one fixture document (requires `medx:import`) |
| `POST` | `/api/medx/workflow/patients/{patient_id}/genomic/reports/{revision_id}/clinician-review` | Append clinician review on a fixed revision |
| `POST` | `/api/medx/workflow/demo/patients/{patient_id}/genomic/seed-catalog` | Demo fixture seed (fixture principal headers) |

Workflow must be enabled (`S3M_MEDX_WORKFLOW_ENABLED=true`) and MEDX API enabled for these routes.

## Measured test results

```text
pytest tests/medical/test_genomic_evidence.py -v
15 passed in ~3.5s (2024-06 run on Cloud Agent VM)
```

Scenarios covered: duplicate delivery, conflicting classifications (same version), corrected report with preserved v1 clinician review, missing reference context, different namespaces, wrong-patient binding (API 400), late arrival + `learned_before` replay, revoked genomic source grant, historical `as_of_learned_at` snapshot, citation resolution, conflicting upstream version intake, fixture round-trip, authenticated report card with explicit `unreported` fields.