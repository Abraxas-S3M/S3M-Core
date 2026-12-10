# MEDX site policy release

Synthetic MEDX pilots version clinical and operational rules as YAML fixtures. The site policy release process adds an operator-controlled **release reference** per site and capability so draft changes can be previewed, independently approved, activated on a schedule, paused, or rolled back without corrupting historical replay.

## Capabilities (existing validators)

| Capability | Config fixture | Validator |
|------------|----------------|-----------|
| `fhir_conformance` | `medx_fhir_backend.yaml`, staging overlay | Intake shape checks in `site_policy/validators.py` |
| `access_lifecycle` | `follow_up_policy_v1.yaml` | `FollowUpPolicy.from_mapping` |
| `terminology` | `genomics_verified_mappings_v1.yaml` | `load_verified_mappings` |
| `coverage` | `medx_cohort_policy_v1.yaml` | `CohortPolicy.from_mapping` |
| `referral` | `medx_task_router.yaml` | Task router policy version + task tables |
| `export` | `federated_research_release_policy_v1.yaml` | `load_release_policy` |

Baseline bindings live in `configs/medical/medx_site_policy_release_baseline_v1.yaml`. Runtime state is stored in `data/medical/site_policy_release.db` (override with `S3M_MEDX_SITE_POLICY_DB`).

## Release reference

Each active site record contains:

- `release_reference_id` — unique activated bundle for that site
- `capabilities` — map of capability → `{ policy_ref, content_digest }`
- `paused` — when true, new work must not pick up live binding changes (fail closed in resolver)

Artifacts (obligations, reviews, exports) store `site_policy_release_ref` and/or rows in `artifact_pins` so decisions remain attributable after rollback.

## In-flight migration rules

Defaults from the baseline YAML:

- `access_lifecycle`, `coverage`: **carry_forward_with_review** — open obligations keep their pinned release ref; preview lists cases needing review
- `terminology`, `export`: **require_approved_migration**
- `fhir_conformance`, `referral`: **carry_forward**

## Operator flow

1. Authenticate with fixture actor `site-policy-operator` (`medx:policy_admin`) using demo headers documented in `MEDX_WORKFLOW_HANDOFF.md`.
2. **Draft** a capability patch for one or more sites.
3. **Preview** (dry-run) to see field deltas, queue / due-window / mapping / grant / destination changes, tasks affected, and cases needing review.
4. **Submit** for approval, then have a **different** approver (`site-policy-operator-approver`) approve (dual control).
5. **Activate** atomically per site in the draft scope; optional `reconcile: true` leaves a recoverable pending row until reconciliation completes.
6. **Pause** / **unpause** the site binding to halt new behavior without rewriting history.
7. **Rollback** restores the prior release reference for **future** actions only; artifact pins from the superseded release remain unchanged.

## API checks

All routes are under `/api/medx/site-policy/` and require `S3M_MEDX_API_ENABLED` and `S3M_MEDX_WORKFLOW_ENABLED`.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/release-reference?site_id=` | Current binding and recent history |
| POST | `/drafts` | Create draft (`site_ids`, `capability`, `proposed_content`) |
| POST | `/drafts/{id}/preview` | Dry-run impact |
| POST | `/drafts/{id}/submit` | Move to pending approval |
| POST | `/drafts/{id}/approve` | Independent approval |
| POST | `/drafts/{id}/activate` | Apply within site scope (`reconcile` optional) |
| POST | `/sites/{site_id}/pause` | Pause new behavior |
| POST | `/sites/{site_id}/unpause` | Resume |
| POST | `/sites/{site_id}/rollback` | Prior release for future actions |
| POST | `/replay-checkpoints` | Pin release ref at checkpoint |
| GET | `/replay-checkpoints/{id}/guard?site_id=` | Fail closed if live release drifted |

### Example: coverage suppression dry-run then activate (site-alpha)

```bash
export H='X-Medx-Fixture-Actor: site-policy-operator' 'X-Medx-Fixture-Token: medx-synthetic-fixture-v1'
curl -sS -H "$H" -H 'Content-Type: application/json' \
  -d '{"site_ids":["site-alpha"],"capability":"coverage","proposed_content":{"suppression_threshold":10}}' \
  http://localhost:8000/api/medx/site-policy/drafts

curl -sS -X POST -H "$H" http://localhost:8000/api/medx/site-policy/drafts/<draft_id>/preview

# Approver header → submit, approve, activate; response lists task-alpha-cohort-suppression-review
```

## Historical replay

Register a checkpoint with `POST /replay-checkpoints` before policy activation. After activation, `GET .../guard` returns **412** if the live site release no longer matches the pinned checkpoint — case replay and audit flows must use event snapshots, not refreshed YAML loaders.

## Tests

`pytest tests/medical/test_site_policy_release.py` covers conflicting drafts, unapproved activation, single-site activation, in-flight obligations, rollback vs pins, coverage dry-run/activate task list, replay guard, and the HTTP operator path.