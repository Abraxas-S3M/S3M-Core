# Contributing to MEDX (parallel agents)

MEDX lives under `src/medical/**`, `src/api/medical_*_routes.py`, `configs/medical/**`, and `tests/medical/**`. This repository is **public** and **synthetic-only**.

## Non-negotiables

- Never commit PHI, credentials, or runtime SQLite stores. Databases belong under `data/medical/<domain>/` (gitignored).
- Inference stays off by default (`configs/medical/medx_engines.yaml`, `medx_inference_enabled()`, `MedxModelGateway.invoke`).
- AI output is **DRAFT — clinician review required** until a human approves clinical action.
- No network in unit tests; use fixtures and fakes.

## Router convention (MX-03)

- One module per domain: `src/api/medical_<domain>_routes.py`
- Export `router: APIRouter` (legacy `*_router` names may remain as aliases).
- `src/api/medical_router_registry.py` discovers modules and `src/api/server.py` calls `mount_medical_routers(app)` once.
- Import failures log at WARNING and appear on `GET /api/medical/system/routers` (policy admin principal).

## Platform hooks

Import from `src/medical/platform_hooks.py`:

- `require_consent(category, purpose)` — decorator scaffold (MX-07 replaces logic)
- `append_audit(domain, event, payload)` — hash-chained audit rows
- `schedule_notification(...)` — intent-only store (MX-08 delivers)
- `t(key, locale="en", **kwargs)` — translations

## Translations

- Files: `configs/medical/i18n/<domain>.en.json` and `<domain>.ar.json`
- Loader: `src/medical/i18n.py` (duplicate keys fail; en/ar parity enforced in CI)

## Intended use

- Schema: `docs/medical/intended_use/_schema.yaml`
- One YAML per module with `status: synthetic_engineering` until clinical evaluation

## New domain generator

```bash
python scripts/medical/new_domain.py <name>
```

Creates module skeleton, routes, tests, i18n stubs, and intended-use file.

## Shared files (coordinate before editing)

`src/api/server.py`, `pytest.ini`, `.github/workflows/medx-ci.yml`, `configs/medical/medx_sources.yaml`, and `tests/medical/test_wiring_audit.py` are touched only by designated repair prompts.