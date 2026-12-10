# MEDX department follow-up team inbox

Synthetic department queue layered on Prompt 05 obligations, companion exchange, and versioned coverage.

## Fixture

- `configs/medical/medx_follow_up_department_v1.yaml` — team members, grants, coverage schedule v1, escalation milestones, referral teams, authorized urgency sources.
- Reuses `configs/medical/follow_up_policy_v1.yaml` obligation state, expected revisions, and transfer rules.

## Modules

| Path | Role |
|------|------|
| `src/medical/follow_up/team_inbox/policy.py` | Department fixture loader |
| `src/medical/follow_up/team_inbox/coverage.py` | Local timezone, holidays, unavailable periods, named fallback |
| `src/medical/follow_up/team_inbox/service.py` | Queue build, referrals, durable escalation worker |
| `src/medical/follow_up/team_inbox/queue.py` | Deterministic ordering + `priority_explanation` |
| `src/medical/workflow/team_inbox_access.py` | Patient/source grants before counts |

## HTTP

| Method | Path |
|--------|------|
| `GET` | `/api/medx/workflow/follow-up/team-inbox` |
| `POST` | `/api/medx/workflow/follow-up/team-inbox/process-escalations` |
| `GET` | `/api/medx/workflow/demo/follow-up-team-inbox` (fixture app) |

## Verification

```bash
PYTHONPATH=. python3 -m pytest tests/medical/test_follow_up_team_inbox.py -q
```