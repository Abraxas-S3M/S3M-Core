# MEDX 10-minute demo script (MX-34)

Synthetic data only. Inference is **off** (`execution_enabled: false` in `configs/medical/medx_engines.yaml`).

## Before the room

From a clean clone:

```bash
chmod +x scripts/medical/demo_up.sh
./scripts/medical/demo_up.sh
```

Confirm the startup banner reports all four journeys **passed** and open `http://127.0.0.1:8765/medx-demo/`.

## Minute 0–2 — Safety and scope

- State: **DRAFT — clinician review required** on every algorithmic surface.
- Open operator view: `/medx-operator-demo/` — show API enabled, inference disabled.
- Mention journeys A–D are automated under `tests/medical/e2e/` (nightly `slow` CI).

## Minute 2–4 — Journey A (returning service member)

1. Patient PRO capture: `/medx-patient-demo/inputs_pro.html` (synthetic PHQ-9).
2. Wearable ingest is exercised in CI; narrate RPM enrolment updating programs.
3. Commander readiness (aggregates only): `GET /api/medical/military/readiness/unit/unit-bravo` with fixture principal.
4. Telehealth brief with citations: schedule visit via API docs `/docs` → `POST /telehealth/visits/launch-from-pet` then `POST /telehealth/visits/{id}/brief`.

## Minute 4–6 — Journey B (T2D + supplements + PGx)

1. Supplements capture: `/medx-patient-demo/inputs_supplements.html`.
2. Interaction screen: `POST /api/medical/interactions/screen` with `metformin`, `berberine`, and PGx phenotypes (`SLCO1B1: decreased_function`).
3. Explain **Treatment Route Scores** — rosuvastatin ranks above simvastatin (R3 ordering).
4. Patient status report approval gate (bilingual en/ar) via `/api/medical/reports` routes after clinician approval.

## Minute 6–8 — Journey C (incidental lung nodule)

1. Workbench follow-up inbox: `/medx-hospital-workbench/` — overdue imaging obligation narrative.
2. CI path: deterministic follow-up extraction → obligation → escalation → audited closure (no model bypass).

## Minute 8–10 — Journey D (oncology tumor board)

1. Workflow demo genomics panel: `POST /api/medx/workflow/genomics/seed` then `GET /api/medx/workflow/genomics/review-panel?patient_id=patient-genomics-primary`.
2. Ingest curated release fixtures (reinterpretation watch) via demo routes.
3. Close with **reinterpretation watch** — duplicate release receipts do not double-notify.

## Release checklist

See `docs/medical/MX-34_RELEASE_CHECKLIST.md`.