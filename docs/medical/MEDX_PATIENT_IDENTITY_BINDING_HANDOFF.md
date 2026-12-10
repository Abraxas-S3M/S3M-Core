# MEDX patient identity binding — synthetic MPI review

**Status:** Engineering / synthetic evaluation only — not clinically validated.

## Concepts

- **Source patient identity key:** `(tenant_id, assigning_authority, source_namespace, source_identifier)`
- **Mapping version:** immutable row with internal patient key, evidence, effective/recorded time, version number
- **Decision:** reviewer `confirm` | `retire` | `correct` with expected version (409 on stale)
- **Pending intake:** insufficient demographic evidence → `restricted` identity review queue
- **Conflict:** confirmed mapping for another internal patient → open conflict + pending mapping

## Schema

PET profile DB migration **v6** (`src/medical/pet/schema.py`):

- `patient_source_identity_keys`, `patient_identity_mapping_versions`, `patient_identity_current`
- `patient_identity_decisions`, `patient_identity_conflicts`, `identity_intake_evidence`
- `identity_correction_reprocess`

Workflow DB: `identity_correction_briefs` for Change Brief reconsideration hooks.

## API (`/api/medx/workflow/identity/*`)

| Route | Capability |
|-------|------------|
| `GET /review-queue` | `medx:review` |
| `POST /propose` | `medx:import` |
| `POST /confirm`, `/retire`, `/correct` | `medx:review` |
| `GET /reviewer-view` | `medx:review` |
| `GET /patient-chart` | `medx:read` |

## Tests

```bash
python3 -m pytest tests/medical/test_patient_identity_binding.py -q
```

Synthetic fixtures: `src/medical/pet/identity_binding/fixtures.py`