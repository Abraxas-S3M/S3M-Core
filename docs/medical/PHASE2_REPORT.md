# Abraxas S3M MEDX — Phase 2 Integration Report

**Branch:** `feature/s3m-medx-phase2-upstream`  
**Pull request:** #491  
**Date:** 2026-12-09  
**Status:** Engineering staging — not clinically validated; do not merge without human review.

## Scope completed

Phase 2 begins wiring the twelve acquired upstream repositories into the MEDX healthcare domain using **catalog metadata and interface contracts only**. No upstream repositories were executed, cloned inside CI, or invoked at runtime on this agent. Pinned commits were verified against public GitHub. The Hetzner path `/opt/S3M-MEDX/upstream-sources/` was not available in this environment; audits used the MEDX catalog SHAs instead.

### 1. Upstream review (12 repositories)

| Name | Pinned SHA | License (SPDX) | Integration tier |
|------|------------|----------------|------------------|
| medgemma_examples | `311b045` | Apache-2.0 | Model notebook reference |
| synthea | `0857400` | Apache-2.0 | Synthetic FHIR producer |
| hapi_fhir | `af37885` | Apache-2.0 | FHIR reference backend |
| medplum | `cbd3db1` | Apache-2.0 | **Primary FHIR staging** |
| ohif | `57804a9` | MIT | DICOM viewer |
| monai | `b20a479` | Apache-2.0 | Imaging ML |
| atlas3 | `394e682` | Apache-2.0 | OHDSI cohort research |
| cbioportal | `40e3581` | Apache-2.0 | Oncology genomics |
| civic_v2 | `51292dc` | MIT | Molecular evidence |
| pyhealth | `0908f80` | MIT | Predictive analytics research |
| scgpt | `cebd6fa` | MIT | Experimental single-cell |
| boltz | `b1ebfc4` | MIT | Experimental structure |

Structured audits: `configs/medical/medx_upstream_audits.yaml`  
API: `GET /api/medx/audits`

### 2. Primary FHIR backend selection

**Medplum** is designated the primary FHIR backend for Phase 2 synthetic Patient 360 staging (`configs/medical/medx_fhir_backend.yaml`). Rationale: modern FHIR R4 REST surface, Apache-2.0 license, and alignment with API-first sovereign deployment without starting a JVM stack inside S3M-Core. **HAPI FHIR** remains the documented enterprise interoperability reference. Runtime continues to serve **in-process synthetic bundles** until operators admit a live server.

### 3. Patient 360 expansion

`build_patient_360` now includes:

- Medical history and **patient timeline**
- **Laboratory results** (HbA1c + creatinine synthetic observations)
- Medications, allergies, **radiology reports**
- **Clinical evidence** (research adapter citations, non-directive)
- **AI insights** requiring clinician review (deterministic baseline; no model weights)
- **FHIR backend** descriptor and **integration snapshot**

### 4. Integration interfaces

Contract-only adapters under `src/medical/integrations/` for OHIF, MONAI, cBioPortal, CIViC, OHDSI Atlas3, PyHealth, plus **experimental** scGPT and Boltz (`experimental: true`, segregated from clinical paths).  
API: `GET /api/medx/integrations`

### 5. Model admission (future inference)

`src/medical/admission.py` evaluates MedGemma 2 E4B, MedGemma 2 26B, and CellGemma manifests under fail-closed rules. All catalog models remain `inference_enabled: false`; no weights downloaded.  
API: `GET /api/medx/admission`

### 6. Security and boundaries preserved

- Synthetic FHIR only; no PHI
- No changes to military inference routes
- `auto_execute: false` on all integrations
- `S3M_MEDX_INFERENCE_ENABLED` remains default false
- Clinical safety guards unchanged (`src/medical/clinical_safety.py`)

## Tests

```bash
pytest tests/medical/ -q
```

Phase 2 coverage: `tests/medical/test_phase2_integration.py`

## Rollback

Revert this branch to Phase 1 commit `60f0900` or disable MEDX API via `S3M_MEDX_API_ENABLED=false`. No database or R2 mutations are performed by Phase 2 code paths.

## Next steps (operator)

1. Legal review of catalog SPDX summaries vs. embedded third-party assets in each upstream tree.
2. Manual malware/source scan on Hetzner clones before any sandbox execution.
3. Admit Medplum or HAPI in an isolated VPC; connect synthea exports before live FHIR.
4. Complete gated Hugging Face license acceptance before MedGemma weight acquisition.