# Producer evidence snapshot handoff (Prompt 13)

**Status:** Synthetic checkpoint only; live model execution remains disabled.

## Contract versions

| Version | Id | Materialize findings |
|---------|----|----------------------|
| v1 | `s3m.medx.specialist_producer.v1` | No — upgrade to v2 with server snapshot |
| v2 | `s3m.medx.specialist_producer.v2` | Yes, when server validation passes |

Server policy: `medx-producer-snapshot-2026.12`  
Snapshot envelope: `s3m.medx.evidence_snapshot.v1`

## Issue snapshot (server)

`POST /api/medx/workflow/producer/evidence-snapshot`

```json
{
  "patient_id": "synthetic-…",
  "bounded_task": "summarize_hba1c_for_review_queue",
  "purpose": "route_specialist_evidence_without_model_weights",
  "committed_revision_key": "<32-char revision key from accepted FHIR delivery>"
}
```

Response includes stable `anchor_id` values, `source_namespace`, `opaque_revision`, `content_digest`, `field_locator`, optional `verified_span`.

## Submit producer (v2 example)

```json
{
  "contract_version": "s3m.medx.specialist_producer.v2",
  "producer_kind": "fixture",
  "tenant_id": "tenant-a",
  "patient_id": "synthetic-…",
  "bounded_task": "summarize_hba1c_for_review_queue",
  "purpose": "route_specialist_evidence_without_model_weights",
  "evidence_snapshot_id": "<server-issued uuid>",
  "authorized_evidence_snapshot": {},
  "producer_id": "s3m.fixture.deterministic_hba1c",
  "producer_version": "1.0.0",
  "candidate_findings": [
    {
      "external_id": "producer-…-hba1c",
      "claim_type": "lab_observation_summary",
      "summary": "Synthetic HbA1c … clinician review required",
      "confidence": 0.71
    }
  ],
  "citation_edges": [
    {
      "edge_type": "derived_from",
      "from_finding_external_id": "producer-…-hba1c",
      "to_anchor_id": "<server anchor_id>"
    }
  ],
  "source_anchors": []
}
```

`POST /api/medx/workflow/producer/submit` with body `{ "contract": { … } }`.

### Server validation result (abbreviated)

```json
{
  "status": "accepted",
  "findings_materialized": 1,
  "server_disposition": {
    "accept": true,
    "materialize_candidates": true,
    "lifecycle_state": "draft_review"
  },
  "validation_results": [
    { "check": "disposition", "passed": true, "detail": "accept" }
  ]
}
```

Rejected submissions return `status: "rejected"`, bounded `rejection_reasons`, and `findings_materialized: 0`.  
Blocked model submissions return `status: "accepted_no_candidates"` with zero materialized findings.

## Fixture vs model identity

- **Fixture:** `producer_kind: "fixture"`, `producer_id` must start with `s3m.fixture.`
- **Model:** `producer_kind: "model"`, `model_run_provenance.run_id` required, admission recomputed on server; inference blocked → zero candidates

## Test commands

```bash
cd /agent/repos/S3M-Core
PYTHONPATH=. python3 -m pytest tests/medical/test_producer_evidence_snapshot.py \
  tests/medical/test_synthetic_checkpoint.py -q

# End-to-end fixture (ingest + issue snapshot + submit)
PYTHONPATH=. python3 scripts/medical/medx_synthetic_demo.py --fresh --seed 42
```

Coverage includes: wrong patient, revoked source, stale snapshot, missing citation, incorrect digest, orphan edge, duplicate submission, unsupported claim type, blocked model provenance, valid fixture, and clinician finding / task immutability on reject.