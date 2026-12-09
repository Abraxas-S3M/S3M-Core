# MEDX Prompt 05 — Follow-up Inbox handoff

Synthetic clinician obligations built on finding records (Prompt 03) and review impact records (Prompt 04). One obligation per `(patient_id, finding_id, policy_id)`.

## Policy fixture

- `configs/medical/follow_up_policy_v1.yaml` — `policy_version: 1`, due window, closure evidence rules, reopen rules, authorized transfer roles.

## Core modules

| Path | Role |
|------|------|
| `src/medical/follow_up/models.py` | Finding, impact, result, obligation, transition types |
| `src/medical/follow_up/repository.py` | SQLite WAL store, idempotency, reconciliation queue |
| `src/medical/follow_up/service.py` | State machine, optimistic `expected_revision`, atomic updates |
| `src/medical/follow_up/workflow_router.py` | Typed action dispatch |
| `src/medical/follow_up/policy.py` | Versioned policy loader |
| `src/medical/follow_up/synthetic_notifications.py` | Demo-only notification bus |

## HTTP routes (`/api/medx/workflow/follow-up/*`)

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/inbox?viewer_id=&role=&status=&patient_id=&overdue_only=` | Filtered inbox + totals after authz |
| `GET` | `/obligations/{obligation_id}` | Obligation state, why open, closure evidence requirements, history |
| `POST` | `/actions` | Typed workflow commands (`FollowUpWorkflowActionRequest`) |
| `GET` | `/notifications/{recipient_id}` | Synthetic demo notifications |

### `POST /actions` — `action` values

- `seed_finding` — registers finding + creates obligation if missing
- `register_result` — stores eligible follow-up result version
- `record_impact` — durable impact + idempotent reconciliation (may reopen)
- `acknowledge` — stays **open**, records ack
- `propose_transfer` / `accept_transfer` / `cancel_transfer`
- `result_arrival` / `result_review` / `close`
- `reconcile` — drain pending impact reconciliation jobs

All mutating obligation actions require `command_key`, `expected_revision`, `obligation_id`, `actor_id`.

## State transitions

```
opened → open
open + acknowledge → open (revision++)
open + propose_transfer → pending_transfer (incumbent still accountable)
pending_transfer + accept_transfer → open (new owner)
pending_transfer + cancel_transfer → open
open|pending_transfer + result_arrival/review → same status
open|pending_transfer + close → closed (validates same-patient result + exact-version review in transaction)
closed + impact(amendment) → open (reopen_kind=recommendation_changed, retains prior closure snapshot)
closed + impact(result corrected/withdrawn) → open (reopen_kind=closure_invalidated)
open + impact → open (attach impact, no clone)
```

## Verification

```bash
cd S3M-Core
python3 -m pytest tests/medical/test_follow_up_inbox.py -q
python3 -m pytest tests/medical/ -q
```

## Rollback

- Disable API: `S3M_MEDX_API_ENABLED=false`
- Remove mount-only routes under `src/api/medical_routes.py` workflow section and delete `src/medical/follow_up/` if reverting the feature entirely.
- Durable demo DB path: `data/medical/follow_up_inbox.db` (safe to delete in non-prod).