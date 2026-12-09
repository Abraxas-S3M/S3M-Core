# Genomic Reinterpretation Watch (Prompt 22 foundation + watch)

**Status:** Synthetic engineering staging only — not clinically validated.

## Prompt 22 evidence foundation

- **Immutable release fixtures:** `src/medical/genomics/fixtures/synth_curated_panel/*.json`
- **Verified mappings registry:** `configs/medical/genomics_verified_mappings_v1.yaml`
- **Loader:** `src/medical/genomics/evidence_foundation/fixtures.py` (content digest verification)
- **Mappings gate:** `src/medical/genomics/evidence_foundation/mappings.py` — no patient impact without verified `patient_id` + `lab_finding_id`

Each release fixture includes source identity, `release_version`, `content_digest_sha256`, `effective_date`, `receipt_date`, and structured assertions with exact synthetic references. Lab interpretations are stored separately in `medx_genomics_lab_finding` and are never overwritten by curated assertions.

## Comparison policy

- **Policy file:** `configs/medical/genomics_reinterpretation_policy_v1.yaml`
- **Version:** `genomics_reinterpretation_compare` v1
- **Outcomes:** `classification_change`, `source_withdrawal`, `conflicting_assertion`, `unchanged_reissue`, `ambiguous_mapping`

Comparison records `match_reason`, `what_changed`, `prior_evidence_version`, `current_evidence_version`, and `rule_id` on every outcome row (`medx_genomics_watch_outcome`).

## Watch service and review routing

- **Service:** `GenomicReinterpretationWatchService` (`src/medical/genomics/watch_service.py`)
- **Review bridge:** `GenomicsReviewBridge` — creates `medx_genomics_review_item`, `medx_follow_up_task`, and append-only `medx_genomics_review_audit`
- **Genetics panel:** `GET /api/medx/workflow/demo/genomics/review-panel` — lab report, evidence release, change detail, prior `medx_clinical_review`, and audit trail side by side
- **Permissions:** `src/medical/genomics/access.py` + fixture actors in `fixture_registry.py` (`care-team-genetics`, `care-team-revoked-genetics`)

Automated matches **do not** set diagnosis, treatment, or patient communication; reviewer actions: `acknowledge`, `defer`, `request_clarification`, `record_interpretation`.

## Launch steps

```bash
cd /agent/repos/S3M-Core
export S3M_MEDX_WORKFLOW_ENABLED=true
export S3M_MEDX_DEMO_DB=data/medx_genomics_demo.sqlite3

PYTHONPATH=. python3 scripts/medical/genomic_watch_acceptance.py
PYTHONPATH=. python3 -m pytest tests/medical/test_genomic_reinterpretation_watch.py -q

# Demo API (fixture headers)
uvicorn src.medical.workflow.demo_app:create_medx_demo_app --factory --host 0.0.0.0 --port 8000
# POST /api/medx/workflow/demo/genomics/seed
# POST /api/medx/workflow/demo/genomics/ingest-release {"fixture_name":"release_v2_pah_reclass.json"}
# GET  /api/medx/workflow/demo/genomics/review-panel?patient_id=patient-demo-genomics-primary
```

## Fixture file SHA-256 (bytes on disk)

Run acceptance script or:

```bash
PYTHONPATH=. python3 -c "from src.medical.genomics.evidence_foundation.fixtures import fixture_catalog; import json; print(json.dumps(fixture_catalog(), indent=2))"
```

## Acceptance scenarios (pytest)

| Scenario | Expectation |
|----------|-------------|
| Unchanged baseline | No review item on first baseline ingest |
| Meaningful update | PAH `classification_change` → open review for primary patient |
| Source withdrawal | FBN1 withdrawal → review for secondary patient |
| Conflicting assertion | PAH benign vs prior pathogenic |
| Ambiguous mapping | BRAF → mapping review queue only |
| Repeated release | `duplicate_receipt` |
| Unchanged reissue | Outcome logged, no extra review item |
| Delayed delivery | New receipt, no duplicate open review |
| Two patients | Primary + secondary items when applicable |
| Revoked access | Queue summary redacted; panel 403 |

**Verified mappings registry SHA-256:** computed at load via `registry_bytes_sha256()`.