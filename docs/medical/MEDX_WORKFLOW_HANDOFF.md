# MEDX workflow baseline handoff

**Repo:** Abraxas-S3M/S3M-Core  
**Reviewed baseline:** `01560ee0be276d60155fba27e7dc4e722faf1b85` (main)

## Recorded checkout (authorization consolidation)

| Item | Value |
|------|--------|
| Pre-change HEAD | `01560ee0be276d60155fba27e7dc4e722faf1b85` |
| Branch | `cursor/medx-auth-consolidation-698c` |

## Feature flags

| Env | Default | Effect |
|-----|---------|--------|
| `S3M_MEDX_API_ENABLED` | on | Legacy `/api/medx/*` read routes |
| `S3M_MEDX_INFERENCE_ENABLED` | off | Model execution |
| `S3M_MEDX_WORKFLOW_ENABLED` | **off** | Persistent `/api/medx/workflow/*` (shared server) |

## Identity (shared workflow server)

| Facility | Path | Use |
|----------|------|-----|
| GUI JWT | `src/api/gui_bridge/auth_routes.py` | Bearer → `sub` |
| Scope file | `configs/medical/medx_workflow_scope.yaml` | JWT `sub` → tenant, capabilities, patient/source grants |
| Principal | `src/medical/workflow/principal.py` | `MedxWorkflowPrincipal` — server-derived only |
| PET adapter | `src/medical/workflow/principal_adapter.py` | Maps workflow principal → `MedxPrincipal` for findings layer |

## Fixture demo (isolated app only)

| Facility | Path | Use |
|----------|------|-----|
| Demo factory | `src/medical/workflow/demo_app.py` | `create_medx_demo_app()` |
| Fixture registry | `src/medical/workflow/fixture_registry.py` | `X-Medx-Fixture-Actor`, `X-Medx-Fixture-Token` |
| Demo routes | `src/api/medical_workflow_demo_routes.py` | Mounted only on demo app (`/api/medx/workflow/demo/*`) |

Fixture headers and mutation controls (`/demo/seed-demo`, `/demo/producer/fixture`, SQLite demo controls) are **not** mounted on `src.api.server:app`.

## Route map — shared server (`medical_router` → `workflow_router`)

Prefix: `/api/medx/workflow`. Gate: `S3M_MEDX_WORKFLOW_ENABLED` + `get_medx_workflow_principal` unless noted.

| Method | Path | Capability / access |
|--------|------|---------------------|
| GET | `/status` | authenticated |
| POST | `/patient360` | `medx:read` + patient from `seed` |
| GET | `/review/queue` | `medx:review` |
| POST | `/import/gate` | `medx:import` + source grant |
| GET | `/patients/{patient_id}/changes` | `medx:read` + patient grant |
| POST | `/patients/{patient_id}/sources/{source_id}/revisions` | patient + source grant |
| POST | `/patients/{patient_id}/changes/read_checkpoint` | patient; actor = principal |
| POST | `/internal/process_pending_impacts/{amendment_id}` | `medx:import` |
| POST | `/ingest/fhir` | `medx:import` + source grant |
| GET | `/brief` | `medx:read`; findings filtered by patient grants |
| GET | `/history/replay` | `medx:read`; tenant scoped |
| POST | `/tasks/{task_id}/assign` | `medx:assignment` + task tenant/patient |
| POST | `/tasks/{task_id}/review` | `medx:review` + scoped task |
| POST | `/tasks/{task_id}/close` | `medx:assignment` + scoped task |
| POST | `/tasks/{task_id}/reopen` | `medx:review` + scoped task |
| POST | `/producer/submit` | `medx:import` + tenant/patient on contract |
| GET | `/findings` | `medx:read` + patient query grant |
| GET | `/findings/{finding_id}` | `medx:read` + object patient |
| POST | `/findings/{finding_id}/reviews` | `medx:review` + object patient |
| GET | `/follow-up/inbox` | `medx:read`; `viewer_id` must match principal; counts scoped |
| GET | `/follow-up/obligations/{id}` | `medx:read` + obligation patient |
| POST | `/follow-up/actions` | capability per action; `actor_id` = principal |
| GET | `/follow-up/notifications/{recipient_id}` | `medx:read`; recipient = principal |

Legacy `/api/medx/patient360` and `/api/medx/patient360/demo` remain seed/`role` RBAC via orchestrator (unchanged).

## Route map — isolated demo app (additional mounts)

| Method | Path | Auth |
|--------|------|------|
| GET | `/demo/patient360` | Fixture headers |
| POST | `/demo/seed-demo` | Fixture + patient grant |
| POST | `/demo/producer/fixture` | Fixture + import capability |
| POST | `/demo/seed`, `/demo/reset`, timeline, change-brief, controls, tasks | Fixture |

## Tests

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical
```

Authorization-focused: `tests/medical/test_workflow_auth_consolidation.py`, `tests/medical/test_workflow.py`, `tests/medical/test_workflow_api.py`.