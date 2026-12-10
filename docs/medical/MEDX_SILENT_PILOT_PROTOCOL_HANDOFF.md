# MEDX imaging follow-up silent pilot — protocol handoff

**Status:** Synthetic engineering evidence only. Not clinically validated. Shadow outputs must not appear on live clinician, patient, or operational task surfaces.

## What was exercised

- Versioned protocol: `configs/medical/medx_imaging_followup_silent_pilot_protocol_v1.yaml`
- Independent reviewer assessments and sealed reference decisions at explicit case checkpoints
- Adjudication when reviewers disagree; corrections recorded as new revisions (prior seals retained)
- Deterministic baseline (`deterministic_baseline_v1`) vs shadow candidates on **frozen** evidence views
- Temporal cutoff: post-checkpoint amendments excluded from earlier evaluation
- Metrics with denominators: follow-up capture, false review items, abstention, citation validity, amendment timing, unresolved cases

## Reproducible run

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.

PYTHONPATH=. python3 scripts/medical/run_medx_silent_pilot_eval.py \
  --report reports/medx_silent_pilot_eval.json

PYTHONPATH=. python3 -m pytest -q tests/medical/test_silent_pilot_eval.py
```

Engineering API (fixture auth only; does not write live workflow tasks):

```bash
export S3M_MEDX_WORKFLOW_ENABLED=true S3M_MEDX_API_ENABLED=true
# Headers: X-Medx-Fixture-Actor, X-Medx-Fixture-Token (see MEDX_PILOT_REHEARSAL.md)
# POST /api/medx/workflow/pilot/silent-eval/run
# GET  /api/medx/workflow/pilot/silent-eval/protocol-agenda
```

## Scenario coverage (synthetic)

| Case | Scenario |
|------|----------|
| `syn-imaging-agree-followup` | Unanimous reference reviewers |
| `syn-imaging-conflicting-reviewers` | Disagreement → adjudication seal |
| `syn-imaging-late-amendment` | Amended report after evidence cutoff |
| `syn-imaging-incomplete-followup` | Expected follow-up; obligation incomplete at cutoff |
| `syn-imaging-incorrect-citation` | Invalid shadow citation fingerprint |
| `syn-imaging-grant-revoked` | Assist abstention when patient grant revoked |
| `syn-imaging-corrected-adjudication` | Reference correction as revision 2 |

Case bodies: `src/medical/silent_pilot/synthetic_cases.py`. Index: `fixtures/medical/silent_pilot/cases_v1.json`.

Shadow evaluation entry point: `src/medical/silent_pilot/shadow_evaluator.py` (`MedxShadowEvaluator`).

The authoritative demo06 workflow (amended reports, accountability, closure) remains in `src/medical/synthetic_case/`; this pilot layer compares assist outputs against adjudicated reference at checkpoints without coupling to production UI.

## Decisions required by the hospital evaluation team

These items are **agenda only** until a clinical owner or evaluation lead approves them:

1. **AG-01** — Confirm silent pilot site list and IRB / privacy pathway (`hospital_clinical_owner`).
2. **AG-02** — Approve numerical acceptance thresholds currently marked `pending_hospital_approval` in the protocol YAML (`evaluation_lead`).
3. **AG-03** — Define the real imaging cohort checkpoint (pre- vs post-amendment milestone) (`radiology_quality_lead`).
4. **AG-04** — Assign independent reference reviewers and adjudication panel (`hospital_clinical_owner`).
5. **AG-05** — Decide whether shadow outputs may appear in any hospital read-only research UI (`evaluation_lead`).

Until AG-02 is resolved, engineering reports report measurements only; placeholder thresholds are **not** applied as pass/fail gates.

## Related modules

| Area | Path |
|------|------|
| Protocol loader | `src/medical/silent_pilot/protocol.py` |
| Adjudication | `src/medical/silent_pilot/adjudication.py` |
| Runner / report | `src/medical/silent_pilot/runner.py` |
| Tests | `tests/medical/test_silent_pilot_eval.py` |