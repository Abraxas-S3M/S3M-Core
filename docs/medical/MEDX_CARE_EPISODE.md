# MEDX care episode service

Care episodes group cross-encounter imaging follow-up without mutating the case ledger, Patient Evidence Twin (PET), follow-up obligation rows, or FHIR intake objects. The demo06 imaging episode is the authoritative synthetic rehearsal.

## Persisted contract

**Database:** `data/medical/medx_care_episode.db` (override `S3M_MEDX_CARE_EPISODE_DB`)

| Table | Purpose |
|-------|---------|
| `care_episode` | Stable `episode_id`, patient/tenant, kind, title, `status` (`open`/`closed`), `membership_revision`, optional `case_id` |
| `care_episode_link` | Versioned membership: one active row per (`episode_id`, `member_kind`, `member_key`) with provenance JSON, `association_state`, optional `case_txn_serial`, reversal columns |
| `care_episode_membership_audit` | Append-only audit when membership revision bumps |

**Link provenance** (`source_evidence`, `reviewer_decision`, `system_inference`) includes `source_ref` (`store`, `entity_type`, `entity_id`, optional `version`) so reviewers open the exact upstream object.

**Association states:** `confirmed`, `missing_encounter_id`, `uncertain` — surfaced in `unresolved_dependencies` until a reviewer confirms or reverses a link.

**Episode vs visit:** `EpisodeTimeline.visits` reports FHIR encounter completion; `open_obligations` and `episode_closed` are independent (finished visit with open follow-up is explicit in `narrative_summary`).

## Reuse of existing services

| Service | Role in episodes |
|---------|-------------------|
| **PET** (`PatientEvidenceService`) | Encounter binding via `encounter_binding.py`; report revisions referenced by `source_ref` |
| **Case checkpoints** (`MedxCaseStore` / `MedxCaseReplayService`) | `timeline_at_case_checkpoint` fences links by `case_txn_serial` |
| **Follow-up inbox** | Obligation/impact/result members; amendment reopen flows reuse existing obligation workflow unchanged |

## HTTP routes (`/api/medx/workflow/care-episodes`)

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/demo06/reset` | Reset demo06 stores + bootstrap `episode-demo06-imaging-follow-up` |
| `POST` | `/demo06/sync` | Project handoff identifiers into episode links (idempotent) |
| `GET` | `/demo06/timeline` | Compact timeline: milestones, `why`, `source_ref`, open obligations, unresolved deps |
| `GET` | `/demo06/timeline/at-checkpoint/{checkpoint_id}` | Historical membership at case checkpoint fence |
| `GET` | `/demo06/timeline/revoked-access` | Read-time radiology milestone redaction demo |
| `POST` | `/demo06/acceptance` | Run full synthetic acceptance sequence (CI/doc parity) |
| `GET` | `/patients/{patient_id}` | List episodes for patient |
| `GET` | `/{episode_id}/timeline` | Timeline for any episode id |
| `POST` | `/links/{link_id}/reverse` | Reviewer reversal with provenance |
| `POST` | `/links/{link_id}/confirm` | Confirm uncertain/missing association |

Requires workflow fixture headers (`X-Medx-Fixture-Actor`, `X-Medx-Fixture-Token`) like other demo06 routes.

## Synthetic imaging follow-up episode (demo06)

**Episode id:** `episode-demo06-imaging-follow-up`  
**Overlap episode:** `episode-demo06-lab-monitoring` (same patient, HbA1c observation)  
**Encounters:** `enc-demo06-radiology` (original/amended CXR bundle), `enc-demo06-ct` (`fixtures/medical/fhir/demo06/demo06_followup_ct.envelope.json`)

Typical sequence:

1. `POST .../synthetic-case/demo06/import/original` (or `care-episodes/demo06/reset` which also resets demo06)
2. `POST .../care-episodes/demo06/sync`
3. Clinician review + follow-up close via existing demo06 routes
4. `POST .../checkpoints/pre-amendment`
5. `POST .../import/amended` → obligation reopens via existing follow-up impact path
6. `POST .../care-episodes/demo06/sync` again
7. `GET .../care-episodes/demo06/timeline`

## Acceptance results

Run:

```bash
PYTHONPATH=. pytest tests/medical/test_care_episode_service.py -q
```

Or HTTP:

```bash
POST /api/medx/workflow/care-episodes/demo06/acceptance
```

Scenarios covered in tests:

- Full report → review → obligation → patient response → result → amendment → second encounter
- Late-arriving CT result link
- Overlapping episodes for one patient
- Incorrect link reversed by reviewer
- Checkpoint reconstruction before amendment
- Revoked radiology access (timeline redaction)
- Idempotent repeat intake/sync
- Visit finished while episode follow-up remains open after amendment

## FHIR intake note

`Encounter` is an **optional** intake resource type (see `INTAKE_OPTIONAL_RESOURCE_TYPES` in `src/medical/fhir/validate.py`) so demo bundles can carry visit context for binding without widening the required chart subset.