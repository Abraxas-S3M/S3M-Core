# MEDX workflow baseline handoff (Prompt 01)

**Repo:** Abraxas-S3M/S3M-Core  
**Reviewed baseline:** `3ba62b967275358414f30c4f7e6509ae05f5d435` (main)  
**Branch:** `cursor/medx-workflow-baseline-cdd5`

## Recorded checkout (this run)

| Item | Value |
|------|--------|
| HEAD | `3ba62b967275358414f30c4f7e6509ae05f5d435` |
| Working tree | Clean at start; local changes on feature branch |
| Python | 3.12 (VM); project targets 3.11+ per `.cursorrules` |

## Applicable instructions

- `.cursorrules` — offline edge tiers, no external API calls, unit tests per module, Python 3.11+, security-first input validation.
- `.cursor/rules/cortex-security.mdc` — fail closed on policy gaps; no silent fallbacks; pytest for changes.

## Request path (legacy read-only API)

```text
src/api/server.py          → optional include medical_router
src/api/medical_routes.py  → /api/medx/*
src/medical/orchestrator.py
src/medical/patient360.py
src/medical/fhir/backend.py
```

Legacy `POST /api/medx/patient360` still accepts `role` in the body for the synthetic demo RBAC list in `MedxOrchestrator.CLINICAL_ROLES`. Shared `SecurityMiddleware` (`src/security/middleware.py`) only enforces optional global `X-API-Key`; it does **not** establish per-patient authority.

Verified identity facilities reused for workflow:

| Facility | Path | Use |
|----------|------|-----|
| GUI JWT | `src/api/gui_bridge/auth_routes.py` (`_verify_token`, `get_current_user`) | Bearer token → `sub`; MEDX grants from scope file only |
| MEDX scope file | `configs/medical/medx_workflow_scope.yaml` | Maps JWT `sub` → tenant, capabilities, patient/source grants |
| Fixture demo | `src/medical/workflow/fixture_registry.py` | Headers on `/api/medx/workflow/demo/*` only |

## Feature flags

| Env | Default | Effect |
|-----|---------|--------|
| `S3M_MEDX_API_ENABLED` | on | Legacy `/api/medx/*` read routes |
| `S3M_MEDX_INFERENCE_ENABLED` | off | Model execution (unchanged) |
| `S3M_MEDX_WORKFLOW_ENABLED` | **off** | `/api/medx/workflow/*` |

Implementation: `src/medical/flags.py`.

## Workflow route map

All prefixed by `/api/medx/workflow` (mounted from `src/api/medical_workflow_routes.py` via `medical_router`).

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| GET | `/status` | JWT + scope | Capability summary |
| POST | `/patient360` | JWT + scope | Body `seed` only; `role`/`tenant_id`/`patient_id` ignored for auth |
| GET | `/demo/patient360` | Fixture headers | `X-Medx-Fixture-Actor`, `X-Medx-Fixture-Token` |
| GET | `/review/queue` | JWT + scope | Requires `medx:review` |
| POST | `/import/gate` | JWT + scope | Requires `medx:import` + source grant |

Capabilities (`src/medical/workflow/capabilities.py`): `medx:read`, `medx:review`, `medx:assignment`, `medx:import`.

## Authorization boundary

- Workflow disabled → **503** on all workflow routes.
- Workflow enabled, no valid principal → **401**.
- Patient access: server derives `patient_id` from `seed` via `generate_synthetic_bundle`; compared to principal `patient_grants` (supports `*` and `prefix*`).
- Request-supplied role/tenant/patient cannot widen grants.

## Dependency setup

```bash
pip install pytest fastapi httpx pyyaml pydantic
# or: pip install -r requirements-api.txt
```

## Test commands

```bash
python3 -m pytest -q tests/medical
# Last run on this branch: 29 passed, 0 failed
```

Direct smoke (no inference):

```bash
python3 -m pytest -q tests/medical/test_api_medical_routes.py::test_medx_status_endpoint
python3 -c "from src.medical.adapters.registry import adapter_status_map; print(list(adapter_status_map())[:1])"
python3 -c "from src.medical.flags import medx_inference_enabled; assert medx_inference_enabled() is False"
python3 scripts/medical/preflight_acquisition.py --help
```

## Repairs in this prompt

- `src/medical/adapters/registry.py`: `integrated=self.name in {...}` (was undefined `name`).
- New workflow module under `src/medical/workflow/` and routes under `/api/medx/workflow`.

## Prompt 02 blockers

None identified for continuing workflow build-out; JWT actors require entries in `medx_workflow_scope.yaml` (empty by default = fail closed for Bearer auth until configured).