# MEDX care episode browser acceptance (Prompt 57)

**Status:** Engineering staging — **isolated synthetic release** only; not clinically validated.

## Isolated synthetic release

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.
python3 scripts/medical/medx_care_episode_browser_acceptance.py --skip-browser
```

This pins stores under `data/medx_care_episode_acceptance/<run-id>/`, loads approved hospital site contracts (`fixtures/medical/hospital_acceptance/site_*_contract_v1.yaml`), seeds demo06-aligned workflow data, shift-transfer obligations, bilingual patient information requests, and a paused operator handoff queue.

## Browser acceptance suite

```bash
pip install -r requirements-browser-acceptance.txt
python3 -m playwright install chromium
PYTHONPATH=. python3 scripts/medical/medx_care_episode_browser_acceptance.py
```

Or pytest only:

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical/browser/test_medx_care_episode_browser_acceptance.py
```

## Entry points (normal rehearsal paths)

| Role | URL |
|------|-----|
| Clinician (simulated EHR) | `/medx-hospital-ehr/` → workbench → `/medx-demo/` |
| Coordinator | `/medx-demo/` (fixture actor `care-team-coordinator`) |
| Patient | `/medx-patient-demo/` |
| Operator | `/medx-operator-demo/` |

## Artifacts

| Artifact | Path |
|----------|------|
| Versioned acceptance report | `data/medx_care_episode_acceptance/<run-id>/care_episode_browser_acceptance_report.json` |
| Role scripts / fixtures | `data/medx_care_episode_acceptance/<run-id>/role_scripts.json` |

Reports record **which checks executed in a real browser**, completion metrics, dead ends, manual workarounds, Python/Playwright versions, and unresolved usability or hospital approval decisions. Evidence contains **synthetic identifiers only**.

## Unit bootstrap test

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical/test_care_episode_bootstrap.py
```