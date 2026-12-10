# MEDX Patient Companion — Arabic / English (synthetic demo06)

Offline bilingual care-episode messaging layered on verified patient binding, purpose-specific grants, and the existing clinician-to-patient information-request workflow.

## Fixture text

Reviewed copy lives in `fixtures/medical/patient_companion/demo06_bilingual_care_episode.json`. Load into the local store with:

`POST /api/medx/workflow/patient-companion/demo/messages/seed-demo06` (clinician fixture).

## Core modules

| Path | Role |
|------|------|
| `src/medical/patient_companion/messaging_models.py` | Template versions, outbound messages, delivery receipts |
| `src/medical/patient_companion/messaging_store.py` | SQLite tables (same DB as follow-up companion when configured) |
| `src/medical/patient_companion/messaging_service.py` | Approval vs simulated delivery, stale detection, localized requests |
| `src/medical/patient_companion/locale.py` | RTL, mixed-direction isolates, UI strings |
| `src/medical/patient_companion/messaging_views.py` | Patient cards and clinician workbench shaping |

## HTTP (in addition to Prompt 24 routes)

| Method | Path | Actor |
|--------|------|-------|
| POST | `/patient-companion/demo/messages/seed-demo06` | Clinician |
| GET | `/patient-companion/demo/messages/inbox` | Bound patient (`synthetic-patient-demo`) |
| POST | `/patient-companion/demo/messages/language-preference` | Bound patient |
| POST | `/patient-companion/demo/messages/{id}/deliver-simulated` | Bound patient (local adapter only) |
| POST | `/patient-companion/follow-up/requests/localized` | Clinician — template-backed wording + outbound message |

Delivery receipts store the exact `text_shown` and `language_shown`; changing language preference later does not rewrite prior receipts.

## Verification

```bash
python3 -m pytest tests/medical/test_patient_companion_bilingual.py -q
python3 -m pytest tests/medical/test_patient_companion_follow_up.py tests/medical/test_patient_companion.py -q
```

Patient demo UI: `/medx-patient-demo/` (RTL toggle, care message cards, mixed-direction sample line).