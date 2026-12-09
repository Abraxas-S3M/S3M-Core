# Abraxas S3M MEDX — Phase 1 engineering report

**Date:** 2026-12-09  
**Branch:** `feature/s3m-medx-phase1`  
**Pull request:** #490  
**Status:** Engineering staging — not clinically validated; no deployment authorized

## Summary

Phase 1 establishes an isolated healthcare domain under `src/medical/` with synthetic FHIR R4 Patient 360 demos, a model/source registry aligned to Cloudflare R2 quarantine prefixes, acquisition preflight (no automatic downloads), and read-only MEDX API routes. Military quad-engine and production service routes are unchanged except for an additive optional router mount.

## Delivered components

| Area | Location |
|------|----------|
| Build plan (existing) | `docs/medical/MEDX_BUILD_PLAN.md` |
| Source catalog | `configs/medical/medx_sources.yaml` |
| Storage layout | `configs/medical/medx_storage.yaml` |
| Engine bindings (medical-only) | `configs/medical/medx_engines.yaml` |
| Admission manifests | `configs/model_manifests/medgemma_2_e4b.yaml`, `medgemma_2_26b.yaml`, `cellgemma_e4b.yaml` |
| Domain package | `src/medical/` |
| API | `src/api/medical_routes.py` |
| Ops scripts | `scripts/medical/preflight_acquisition.py`, `verify_r2_acquisition.py` |
| Tests | `tests/medical/` |

## R2 prefix layout

- `medx/00-manifests/`
- `medx/01-quarantine-original/`
- `medx/02-security-audited/`
- `medx/03-quantized/`
- `medx/04-deployment-ready/`

Le Chonk weights are referenced via `lechonk_fp8_existing` in the catalog (existing `mistral-le-chonk/` quarantine); no duplicate acquisition path is defined.

## Safety posture

- Synthetic patients only; bundles tagged `urn:medx:synthetic`.
- `human_review_required` on all AI insight payloads; inference disabled by default.
- Treatment-order language guard in `src/medical/clinical_safety.py`.
- Gated MedGemma weights remain `not_acquired`; preflight fails closed without HF token and pinned revisions.

## Rollback

- Remove or disable router: set `S3M_MEDX_API_ENABLED=false` or revert `src/api/server.py` medical import block.
- Delete `src/medical/` and `tests/medical/` if abandoning the domain (no military coupling).

## Test execution

Run:

```bash
python -m pytest tests/medical/ -q
```

**Local agent run (2026-12-09):** `python3 -m pytest tests/medical/ -q` → **13 passed**, 0 failed.