# Patient Evidence Twin — cross-source reconciliation handoff

**Status:** Synthetic evaluation only — not clinically validated.

## Data model (four distinct concepts)

1. **Source resource identity** — tenant, feed, namespace, source version, payload.
2. **Verified patient mapping** — curated MPI mapping from feed-local patient id to internal patient id.
3. **Proposed relationship** — cross-feed clinical event link with explanation, reason codes, matching rule version.
4. **Review decision** — authorized confirm / reject / reverse with version checks and immutable history.

## Deterministic demo cases

| Case ID | Internal patient | Expected outcome |
|---------|------------------|------------------|
| `pet-case-verified-hba1c` | `urn:medx:internal:patient:verified-001` | Shared event id → **confirmed** link |
| `pet-case-ambiguous-creatinine` | `urn:medx:internal:patient:ambiguous-002` | Similar labs, no shared id → **proposed** (human review) |

## API (requires `S3M_MEDX_API_ENABLED`)

- `GET /api/medx/pet/handoff` — both example cases materialized for operators.
- `POST /api/medx/pet/deliver?case_id=...&feed_b_first=false` — ingest dual feeds.
- `GET /api/medx/pet/timeline` — lineage, disagreements, reconciliation status.
- `GET /api/medx/pet/candidates` — tenant/patient scoped search.
- `POST /api/medx/pet/review` — confirm, reject, reverse.
- `GET /api/medx/pet/change-brief` — impact entries after reversal/correction.

## Tests

```bash
python -m pytest tests/medical/test_evidence_twin_reconciliation.py -q
```