# MX-34 release checklist

Use before tagging a MEDX demo release. All items must pass on a clean clone.

## Safety

- [ ] `configs/medical/medx_engines.yaml` has `execution_enabled: false`
- [ ] `S3M_MEDX_INFERENCE_ENABLED` unset or `false` in demo/runtime env
- [ ] `python3 -c "from src.medical.flags import medx_inference_enabled; assert not medx_inference_enabled()"`
- [ ] `python3 scripts/medical/run_e2e_journeys.py` exits 0 (journeys + release scans)

## Data hygiene

- [ ] No `*.db` / `data/medical/**` committed (`git status` clean after demo)
- [ ] No PHI-like literals in MX-34 paths (heuristic scan in `run_release_safety_checks()`)

## Automated journeys (CI nightly `medx-slow`)

- [ ] Journey A — returning service member
- [ ] Journey B — T2D + supplements + PGx route scores
- [ ] Journey C — lung nodule obligation lifecycle
- [ ] Journey D — genomics board + reinterpretation watch

```bash
pytest tests/medical/e2e -q -m slow --tb=short
pytest tests/medical -q -m "not slow and not browser"
```

## Demo script

- [ ] `./scripts/medical/demo_up.sh` seeds DB, runs journeys, serves demo on port 8765
- [ ] Walkthrough matches `docs/medical/DEMO_SCRIPT.md`

## Prerequisites (wave)

- [ ] **MX-33** compliance controls register + compliance report — verify on `main` before production sign-off  
  _(not present at MX-34 authoring; do not implement MX-33 in this branch)_