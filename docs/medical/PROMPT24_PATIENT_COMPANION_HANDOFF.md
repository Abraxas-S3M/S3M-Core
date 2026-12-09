# MEDX Prompt 24 — Patient companion follow-up exchange

Synthetic two-way channel linking **clinician-owned follow-up obligations** (Prompt 05) to a **patient companion** surface. Reuses `MedxWorkflowPrincipal`, follow-up evidence review (`result_arrival` / `result_review` / `close`), and fixture policies.

## Modules

| Path | Role |
|------|------|
| `src/medical/patient_companion/models.py` | Information request, patient response, sharing grant |
| `src/medical/patient_companion/service.py` | State machine + follow-up bridge |
| `src/medical/patient_companion/repository.py` | SQLite tables co-located with follow-up DB |
| `src/medical/patient_companion/views.py` | Patient-redacted views (`received` / `under_review` / `recorded`) |
| `configs/medical/patient_companion_policy_v1.yaml` | Consent, result kind mapping |
| `configs/medical/follow_up_policy_v1.yaml` | Adds `patient_report` eligible kind |

## HTTP (`/api/medx/workflow/patient-companion/follow-up/*`)

Coexists with Prompt 24 PET contribution routes at `/api/medx/workflow/patient-companion/demo/*`.
Demo fixture mount mirrors under `/api/medx/workflow/demo/patient-companion/follow-up/*`.

| Method | Path | Principal |
|--------|------|-----------|
| GET | `/home?patient_id=` | Patient (`medx:patient_respond`) or clinician read |
| GET | `/obligations/{id}/requests` | Clinician review |
| POST | `/requests` | Clinician creates linked information request |
| POST | `/requests/{id}/withdraw` | Clinician withdraw |
| POST | `/requests/{id}/responses` | Patient submit (idempotent `command_key`) |
| POST | `/responses/{id}/review` | Clinician registers `patient_report` result + review |
| POST | `/responses/{id}/close-obligation` | Clinician close (exact-version review required) |
| POST | `/sharing/grant?patient_id=` | Patient optional device/diary consent |
| POST | `/sharing/revoke?patient_id=&scope=` | Patient revoke consent |

## Fixture actors

- `demo-patient-alex` — `medx:patient_respond`, grant `patient-demo-alex`
- `care-team-coordinator` — issues requests and reviews responses

## Verification

```bash
python3 -m pytest tests/medical/test_patient_companion_follow_up.py -q
python3 scripts/medical/medx_patient_companion_demo.py
```

## Unresolved integration points

- Workflow demo static UI inbox still uses SQLite **demo tasks** (`/workflow/demo/follow-up-inbox`); Prompt 05 obligation inbox is separate. Patient companion clinician actions are available via API; inbox tab does not yet render linked requests inline (use API bundle or extend inbox view).
- JWT workflow scope file `medx_workflow_scope.yaml` has empty `actors`; production JWT patients need explicit entries (fixture demo is complete).