# MEDX follow-up review summary export (simulated hospital)

Clinician-authored **review summary** export from the workflow workbench to a **simulated hospital receiver only**. Medication orders and automated treatment decisions are excluded by destination policy.

## Modules

| Path | Role |
|------|------|
| `src/medical/follow_up_export/` | Draft versioning, authorization filter, approval binding, delivery ledger |
| `configs/medical/medx_hospital_summary_export_v1.yaml` | Destination format, field allowlist, excluded categories |
| `src/medical/follow_up_export/simulated_receiver.py` | In-process stand-in for `future_hospital_endpoint` |

## HTTP (`/api/medx/workflow/follow-up/summary-export/*`)

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/contract` | Simulated receiver contract + allowlisted fields |
| `POST` | `/drafts` | Versioned draft from case checkpoint, reviewed finding, obligation |
| `GET` | `/drafts/{draft_id}/preview` | Exact receiver payload the hospital will see |
| `POST` | `/drafts/{draft_id}/approve` | Approval bound to draft version, destination, checkpoint, owner |
| `POST` | `/drafts/{draft_id}/send` | Idempotent send (`client_request_id`) |
| `GET` | `/deliveries/{delivery_id}` | Durable delivery record |
| `POST` | `/deliveries/{delivery_id}/reconcile` | Poll apply status without resend |

Capabilities: `medx:review` for draft/approve/send; `medx:assignment` for reconciliation.

## Receiver semantics

- **Transport acceptance** (`transport_accepted`): simulated endpoint accepted the POST body.
- **Apply confirmation** (`apply_confirmed`): separate poll attests the receiver applied the summary to the chart.
- Operator uncertain delivery: call **reconcile** with the existing `delivery_id` — never mint a new `client_request_id` for status checks.

## Environment

| Variable | Default |
|----------|---------|
| `S3M_MEDX_FOLLOW_UP_EXPORT_DB` | sibling of `S3M_MEDX_FOLLOW_UP_DB` or `data/medical/follow_up_summary_export.db` |
| `S3M_MEDX_REVOKED_EVIDENCE_IDS` | Comma-separated revision ids; revokes pending approvals at send time |

## Verification

```bash
cd /agent/repos/S3M-Core
PYTHONPATH=. python3 -m pytest tests/medical/test_follow_up_summary_export.py -q
```

Scenarios covered in tests: accept + apply confirmed, rejection, transport timeout, apply unknown + reconcile, duplicate `client_request_id`, obligation change before send, receiver downtime, evidence grant revocation, contract field list vs payload digest.