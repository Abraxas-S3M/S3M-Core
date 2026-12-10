# MEDX care-episode closed-loop referral (synthetic)

Radiology sending team hands off an open follow-up to a receiving pulmonary clinic inside a fixed fixture scope. The workflow composes Follow-up Inbox transfer semantics, clinician-reviewed summary export, and the simulated hospital receiver.

## Policy

| Path | Role |
|------|------|
| `configs/medical/medx_care_episode_referral_v1.yaml` | Fixture patient, teams, destination, preview link allowlists |
| `src/medical/care_episode/referral/` | Service, repository, scoped previews |

## Operational events

| Event | Accountability note |
|-------|---------------------|
| `referral_prepared` | Sending team; proposes inbox transfer to receiving owner |
| `referral_approved` | Sending owner approves export draft bound to evidence digest |
| `delivery_acknowledged` | Transport only — **does not** transfer follow-up ownership |
| `receiving_team_accepted` | Authorized receiving owner accepts inbox transfer |
| `information_requested` | Receiving team documents an information need |
| `declined` | Receiving team declines; transfer canceled, sending team accountable |
| `closed` | Terminal state after acceptance |

## HTTP (`S3M_MEDX_WORKFLOW_ENABLED`)

Prefix: `/api/medx/workflow/care-episode/referral`

| Method | Path |
|--------|------|
| `POST` | `/prepare` |
| `POST` | `/{referral_id}/approve` |
| `POST` | `/{referral_id}/send` |
| `POST` | `/{referral_id}/delivery-ack` |
| `POST` | `/{referral_id}/accept` |
| `POST` | `/{referral_id}/decline` |
| `GET` | `/{referral_id}/preview?audience=sending\|receiving` |
| `GET` | `/{referral_id}/timeline` |

Demo seed (fixture headers only): `POST /api/medx/workflow/demo/care-episode/referral/seed`

## Verification

```bash
cd S3M-Core
PYTHONPATH=. python3 -m pytest tests/medical/test_care_episode_referral.py -q
```