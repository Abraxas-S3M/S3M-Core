# Disease knowledge (MX-52)

## Purpose

Give the Bayesian differential (R4) governed rare-disease knowledge: HPO/Mondo/Orphanet slices,
phenotype similarity ranking, ICD crosswalks via terminology, and a literature-backed LR drafting
pipeline. **R4 numerics are unchanged**; rare candidates append only when callers opt in.

## Data layout

| Path | Role |
|------|------|
| `fixtures/medical/disease_knowledge/slice/` | Tiny committed ontology slice for CI |
| `data/medical/disease_knowledge/store.db` | Runtime SQLite store (gitignored) |
| `data/medical/knowledge_bulk/disease_knowledge/` | Operator bulk imports + SHA-256 manifest (gitignored) |
| `configs/medical/knowledge_sources.d/*.yaml` | Per-source licence + egress metadata (MX-47 fragments) |

## Operator workflow

1. Download HPO/Mondo/Orphanet releases into `data/medical/knowledge_bulk/…` (never commit full sets).
2. Run `python scripts/medical/knowledge_bulk/disease_knowledge_import.py --slice-dir …`.
3. Restart workers so `DiseaseKnowledgeService` rebuilds or reloads the store.

## Clinician workflow

- Map symptoms to HPO (`symptom_texts` / `patient_hpo_ids`) before ranking.
- Request `/api/medical/disease_knowledge/rank` or pass `include_rare_disease_candidates=true` on the
  precision differential endpoint.
- Review `rare_disease_considerations` — each lists **matched phenotypes** as the basis.
- Draft LR tables with `scripts/medical/dx_lr_draft.py`; set `approved_by` after sign-off before clinical mode.

## Prerequisites

- **MX-48** (`src/medical/terminology/`) is not on `main` yet; `terminology_port.py` uses a fixture
  adapter until TerminologyService is available for ICD-11 normalization.

## Licence gates

Sources with `commercial_use` not equal to `allowed` remain disabled unless an operator sets
`licence_cleared: true` with a documented reference (`knowledge_config.assert_licence_policy`).