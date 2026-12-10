# MEDX service-line pilot rehearsal (Prompts 51–59)

**Status:** Engineering staging — **synthetic service-line rehearsal** only; not clinically validated; no hospital deployment.

## One reset command

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.
python3 scripts/medical/medx_pilot_rehearsal.py \
  --run-id hospital-acceptance hospital-acceptance \
  --scenario service-line-connected --reset-only
```

## One rehearsal launch command

```bash
PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py \
  --run-id hospital-acceptance hospital-acceptance \
  --scenario service-line-connected --patient-locale en
```

Arabic patient response variant:

```bash
PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py \
  --run-id hospital-acceptance hospital-acceptance \
  --scenario service-line-connected --patient-locale ar
```

## One verification command

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical/test_service_line_pilot_rehearsal.py
```

Legacy rehearsals remain unchanged:

```bash
# Prompts 41–50 hospital integration (default hospital-acceptance scenario)
PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py --run-id hospital-acceptance hospital-acceptance

# Prompts 21–29 pilot tracks
PYTHONPATH=. python3 scripts/medical/medx_pilot_rehearsal.py run --run-id local
```

## Demo URLs (browser walkthrough)

```bash
PYTHONPATH=. python3 scripts/medical/run_medx_demo.py \
  --db data/medx_hospital_acceptance/hospital-acceptance/pet_workflow_stores/demo.sqlite3
```

| Surface | URL |
|---------|-----|
| Simulated hospital EHR | http://127.0.0.1:8765/medx-hospital-ehr/ |
| Hospital workbench | http://127.0.0.1:8765/medx-hospital-workbench/ |
| Fixture demo (standalone) | http://127.0.0.1:8765/medx-demo/ |

## Artifact locations

| Artifact | Path |
|----------|------|
| Service-line release record | `data/medx_hospital_acceptance/hospital-acceptance/service_line_release_record.json` |
| Operational scorecard | `data/medx_hospital_acceptance/hospital-acceptance/operational_scorecard.json` |
| Offline package verification | `data/medx_hospital_acceptance/hospital-acceptance/package_verification.json` |
| Browser acceptance capture | `data/medx_hospital_acceptance/hospital-acceptance/browser_acceptance_results.json` |
| Offline release manifest | `fixtures/medical/service_line_pilot/offline_release_manifest_v1.json` |
| Operator runbook | `docs/medical/MEDX_SERVICE_LINE_PILOT_RUNBOOK.md` |

## Connected scenario sequence

1. Verify **offline release package** digests for two site profiles (alpha/beta).
2. **Simulated EHR launch** → open imaging encounter episode.
3. **demo06** original import → review cited report → close obligation → checkpoint.
4. Import **amended** report → confirm obligation **reopens**.
5. **Refer** scoped export to receiving site (beta) with approval/receipt.
6. **Shift coverage** transfer to on-call accountable owner.
7. Record **patient response** (English or Arabic) via companion exchange → clinician review.
8. **Close** task with reviewed evidence.
9. **Reconstruct** episode + referral state at saved checkpoint.
10. **Interrupted import** recovery + idempotent replay (no duplicate obligations/referrals).
11. **Two-site isolation** and **grant revocation** probes.
12. Emit **operational scorecard** from persisted case events.

## Engineering vs clinical claims

This rehearsal demonstrates **engineering integration behavior** on synthetic fixtures. It does **not** claim clinical effectiveness, patient outcomes, or approval of external hospital interfaces. Hospital partner decisions remain in the release record `open_hospital_decisions` list.