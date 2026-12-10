# MEDX imaging operational scorecard (synthetic service line)

**Status:** Engineering synthetic care-team metrics only. Distinct from research cohort aggregates and silent-pilot shadow evaluation.

## Recorded inputs (Prompts 52–55)

Fixture bundle: `fixtures/medical/imaging_operational/recorded_episodes_prompt_52_55_v1.json`

| Prompt | Artifact |
|--------|----------|
| 52 | Episode milestones (`obligation_opened`, `source_intake_ready`, …) |
| 53 | Referrals between care teams |
| 54 | Ownership events and patient exchanges |
| 55 | Verified closure evidence |

Policy: `configs/medical/medx_imaging_operational_scorecard_policy_v1.yaml`

## Metrics

- Time to acknowledgment
- Time awaiting receiving-team acceptance
- Overdue follow-up
- Reopen frequency
- Unassigned work
- Response review delay
- Duplicate obligations

Each metric records formula, denominator, time window, policy version, and paused / missing / unresolved handling. Workflow time splits **elapsed**, **wait source intake**, and **system recovery**.

## API (fixture auth)

Prefix: `/api/medx/workflow/operational/imaging`

Headers: `X-Medx-Fixture-Actor: care-team-imaging-lead`, `X-Medx-Fixture-Token: medx-synthetic-fixture-v1`

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/scorecard/compute` | Build scoped team scorecard; optional `supersede_run_id` for recalculation history |
| GET | `/scorecard/history` | Prior scorecards (superseded runs retained) |
| GET | `/episodes/{episode_id}` | Authorized drill-down (patient grant required) |
| GET | `/dashboard` | HTML trend + workload breakdown |
| POST | `/simulation/coverage` | Labeled simulation comparing full vs reduced team coverage |

Store path: `S3M_MEDX_OPERATIONAL_SCORECARD_DB` (default `data/medx_imaging_operational/scorecard.sqlite3`)

## Verification

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical/test_imaging_operational_scorecard.py
```

Scorecard bodies include `verification.verified` reconciling numerators against workflow transitions.