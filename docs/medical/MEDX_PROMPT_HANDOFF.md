# MEDX Prompt 01–02 handoff

**Branch:** `cursor/medx-pet-workflow-b310`  
**Status:** Engineering foundation (synthetic profile only; not clinically validated)

## Durable stores

| Store | Default path | Override |
|-------|----------------|----------|
| Patient Evidence Twin + workflow | `data/medx_patient_profile.db` | `S3M_MEDX_PROFILE_DB` |
| S3M operational GUI state | `data/s3m_operational.db` | (unchanged) |
| R2 model vault | `medx/*` prefixes | configs/medical/medx_storage.yaml |

**Schema version:** `6` in `schema_meta.version` (migrations in `src/medical/pet/schema.py`; v6 adds patient identity binding tables).

See **`docs/medical/MEDX_PATIENT_IDENTITY_BINDING_HANDOFF.md`** for MPI review queue, correction, and reprocess semantics.

### Migration path

1. Empty file → apply migrations `1..CURRENT_SCHEMA_VERSION` on first `PatientEvidenceStore()` open.
2. Future bumps: add `MIGRATIONS[n]` only; never rewrite historical revision rows.

## Prompt 01 — Patient Evidence Twin

- **Principal:** `MedxPrincipal` from headers `X-Medx-Tenant-Id`, `X-Medx-Actor-Id`, `X-Medx-Patient-Scope` (comma list or `*`).
- **Source identity:** `(tenant_id, source_namespace, resource_type, upstream_id)` → one `patient_id`.
- **Revisions:** immutable rows in `source_revisions` with semantic digest (`canonicalization_version=1`), clinical time precision, `medx_accepted_at`, monotonic `commit_seq` (`global_commit_seq`).
- **Intake outcomes:** `accepted`, `duplicate`, `pending` (missing predecessor), `conflicting` (same upstream version, different digest).
- **Version selection:** `source_authority.precedence_rank` + clinical effective time + commit order; history in `binding_head_history` for as-of replay.
- **Service:** `PatientEvidenceService` — `intake`, `current_evidence`, `source_history`, `checkpoint`.

## Prompt 02 — Findings & reviews

- **API prefix:** `/api/medx/workflow` (async handlers use `asyncio.to_thread` for SQLite).
- **Findings:** immutable `finding_revisions`; edges in `finding_evidence_edges` (`supporting` | `contradicting` | `contextual`).
- **Citations:** Unicode code point offsets `[start, end)` on a passage field; fingerprint `sha256` over `offset_unit:start:end:utf8_text`.
- **Reviews:** append-only `clinician_reviews`; stale `expected_revision_id` → `409` (`stale_write`).
- **Synthetic seed:** `POST /api/medx/workflow/seed-demo` — CT report with separate impression / follow-up; finding kind `report_derived_candidate`.

### Example responses (abbreviated)

**Seed:**

```json
{
  "synthetic_label": "SYNTHETIC_IMAGING_WORKFLOW_SEED",
  "evidence_revision_id": "<uuid>",
  "finding": {
    "finding_id": "finding-followup-nodule-001",
    "revision_id": "<uuid>",
    "revision_number": 1,
    "commit_seq": 2
  }
}
```

**Finding detail:**

```json
{
  "finding_id": "finding-followup-nodule-001",
  "finding_kind": "report_derived_candidate",
  "lifecycle_state": "pending_review",
  "claim": {
    "verified_observation": false,
    "derivation": "report_text"
  },
  "edges": [
    {
      "relationship": "supporting",
      "cited_excerpt": "SYNTHETIC — Recommend 3-month CT follow-up..."
    }
  ]
}
```

## Prompt 06 — Forecast ledger

See **`docs/medical/MEDX_FORECAST_LEDGER_HANDOFF.md`** for issuance, outcomes, cohort Brier, demo routes, and extension points.

## Federated research (two-site synthetic)

Approved cohort registry: `configs/medical/federated_research_cohorts_v1.yaml`. Operator handoff: **`docs/medical/MEDX_RESEARCH_HANDOFF.md`**.

## Verification

```bash
cd /agent/repos/S3M-Core
python3 -m pytest tests/medical -q
python3 scripts/medical/medx_forecast_demo.py --fresh
```

**Local verification (2026-12-09):** `133 passed` (full `tests/medical`); forecast demo cohort Brier `0.241942` with 1 eligible observation.

## Patient 360 compatibility

`src/medical/evidence.py` `build_clinical_evidence()` is unchanged; workflow persistence is separate from Patient 360 placeholder citations.