# MEDX FHIR R4 collection Bundle intake (Phase 2)

## Purpose

The same synthetic Patient 360 case can enter MEDX through a **narrow FHIR R4 collection Bundle** instead of the in-process generator. The Phase 2 **Medplum** designation (`configs/medical/medx_fhir_backend.yaml`) is the interface target; runtime remains local and credential-free.

## Supported shape

| Requirement | Value |
|-------------|--------|
| `Bundle.type` | `collection` only |
| Resource types | `Patient` (exactly one), `DiagnosticReport`, `Observation` |
| Patient binding | `Patient.id` must equal envelope `patient_binding_id` |
| Demonstration anchor | `DiagnosticReport.conclusion` (all MEDX locators resolve here) |
| Legacy full chart | `validate_bundle_minimum()` — unchanged generator path |

### References (bundle-local only)

- `entry.fullUrl` including `urn:uuid:…` entries
- Relative `ResourceType/id` within the bundle
- Relative refs prefixed with `source_scope_prefix` (e.g. `urn:medx:intake:medplum-staging/Patient/…`)
- Version history refs `ResourceType/id/_history/versionId` bind an **immutable revision**; predecessor order is **never** inferred from `amended` status or sorted `versionId` strings
- `http(s)://` references are **inert** (recorded, never fetched)

Unresolved required `DiagnosticReport.result` references: **quarantine receipt** per config (or reject if policy changed).

## Outer envelope (v1)

```json
{
  "medx_intake_envelope": "1",
  "source_adapter_id": "medplum_synthetic_staging",
  "patient_binding_id": "patient-demo-06",
  "import_idempotency_key": "unique-per-revision",
  "predecessor": {
    "resource_type": "DiagnosticReport",
    "upstream_id": "rad-demo-06",
    "immutable_revision": "DiagnosticReport/rad-demo-06/_history/1"
  },
  "bundle": { }
}
```

`predecessor` is required only when the adapter asserts an authoritative amended revision (from verified adapter metadata or this envelope — not from FHIR status alone).

## API routes

| Method | Path | Role |
|--------|------|------|
| `POST` | `/api/medx/fhir/bundles/import` | Import one envelope |
| `POST` | `/api/medx/fhir/intake/demo06` | Fresh DB + Prompt 06 fixtures (original → amended) |

## Atomicity and idempotency

- **Atomicity:** validate → begin transaction → persist originals + projections → workflow → commit (or fail closed).
- **Idempotency:** `(source_adapter_id, import_idempotency_key)`; successful replay returns `idempotent_replay: true`.
- **Duplicate `fullUrl`:** conflicting resource digests → reject.

## Workflow (Prompt 06)

Checked-in fixtures under `fixtures/medical/fhir/demo06/`:

1. **Original** radiology conclusion without nodule language → finding `FIND-DEMO06-PULM-NODULE` **stable**, obligation **satisfied**.
2. **Amended** conclusion with nodule language → same finding **affected**, obligation `OBL-DEMO06-CT-FOLLOWUP` **reopened**.

Evidence, change brief, and follow-up questions route through `src/medical/fhir/workflow.py` into the same intake store tables used by the demo API.

## MEDX-local staging rehearsal

See `docs/medical/MEDX_FHIR_STAGING_REHEARSAL.md` for the synthetic fixture simulator, bounded read-only connector, checkpoint resume, and operator commands (`scripts/medical/medx_fhir_fixture_replay.py`).

## Future Medplum staging adapter

A Medplum staging connector should:

1. Authenticate out-of-band (not in S3M-Core CI).
2. Emit envelope v1 with `source_adapter_id: medplum_synthetic_staging`.
3. Populate `predecessor.immutable_revision` from server `_history` when submitting amendments.
4. `POST` the envelope to `/api/medx/fhir/bundles/import` without altering resource payloads.

No live Medplum server is started from this repository.