# Abraxas S3M MEDX — Phase 1 build and acquisition plan

**Product:** Abraxas S3M MEDX
**Home:** `Abraxas-S3M/S3M-Core`, feature branch `feature/s3m-medx-phase1`
**Status:** PLANNING / ENGINEERING STAGING, not clinically validated, no deployment authorized
**Date:** 2026-12-09

## Mission
Build a **separate healthcare domain within S3M-Core**: sovereign, auditable, hospital-compatible intelligence platform for longitudinal patient record summaries, clinical evidence retrieval, radiology report review, and later precision medicine research. Reuse **approved** S3M orchestrator and security patterns, but do not intermix medical data with military/C4ISR paths or training datasets.

## Hard boundaries
1. `S3M-Core` remains the central source repository. Implement medical packages under `src/medical/` with unit tests under `tests/medical/`, an isolated API router under `src/api/medical_routes.py`, and a future UI integration contract only.
2. **The existing GitHub repository is public.** Never commit patient data, credentials, model files, clinical records, secrets, access tokens, exports, or de-identified patient data obtained from hospitals. Synthetic test fixtures must be clearly labeled as synthetic and generated with a reproducible seed.
3. No clinical use without validation and review of intended use. Outputs must be clinician-review-required, display provenance, identify model version, disclose uncertainty and distinguish real records from research hypotheses. No autonomous diagnosis, prescriptions, patient-specific dosage adjustment, treatment orders, or patient care actions.
4. No real patient information in the current S3M shared R2 vault. Create a dedicated, access-controlled healthcare environment and data governance plan before any hospital-facing deployment.
5. Keep all newly acquired upstream model files unmodified in private `s3m-vault/medx/01-quarantine-original/` **only for public model artifacts, not patient records**. Maintain manifests under `medx/00-manifests/`. Do not put weights in GitHub, run untrusted upstream code, or silently install dependencies.
6. Downloading open weights and cloning source repositories do **not** establish a clinically validated tool. Perform licensing/terms review, pinned revisions, complete inventory and hashes, malware/source review, deployment compatibility, privacy review, and model evaluations before promotion.
7. Existing S3M services and military routes must remain unchanged. No automatic Hetzner restart, Docker deploy, R2 mass transfer or GPU provisioning.

## Initial product modules
- **Patient 360:** synthetic longitudinal FHIR R4 patient record assembled from provenance-preserving resources (Patient, Encounter, Observation, Condition, MedicationRequest, AllergyIntolerance, DiagnosticReport).
- **Evidence:** approved guideline/literature lookup behind connector contracts; citation and guideline-version display.
- **Radiology reports:** parse and summarize synthetic DiagnosticReport text first; OHIF/MONAI DICOM connection is a later sandbox stage, not live patient deployment.
- **Clinical review:** clinician-facing structured summary, evidence links, unanswered questions, audit record; human approval mandatory.
- **Research:** experimental drug/perturbation modeling isolated from clinical treatment workflows.

## Phased implementation
P0. Catalog upstream model/repo sources with exact IDs and license gates; pin commits; preflight R2 and HF access without downloading weights.
P1. `src/medical` scaffolding, synthetic-patient fixture generator, FHIR R4 validation, isolated routes returning structured synthetic data, tests.
P2. Pluggable MedGemma E4B (lightweight) and MedGemma 26B inference backends with guarded runtime feature flags; compare to read-only deterministic baseline. License authorization required.
P3. CellGemma research sandbox, separate model routing and provenance, no patient-specific treatment recommendations.
P4. OHIF/MONAI integration in synthetic DICOM lab, multi-institution authorization and performance/regulatory evaluation.
P5. Human-reviewed institutional pilot with hospital approval, privacy agreements, hazard analysis and continuous evaluation.

## Model priorities
1. `google/medgemma-2-E4B-it` — compact medical multimodal; gated Health AI Developer Foundations usage terms; ~16 GB safetensors checkpoint.
2. `google/medgemma-2-26B-A4B-it` — larger medical MoE; gated terms; ~52 GB weight files; GPU evaluation requires substantial hardware.
3. `google/cellgemma-e4b` — cellular research model; Apache-2.0; ~15.6 GB repository listing.
4. `Mistral Large 4 Le Chonk` — already in S3M R2 quarantine under `mistral-le-chonk/`; optional general reasoning engine pending *separate* validation, do not duplicate download or activate in medical domain.

`MedGemma` repository **source code** is Apache-2.0, but its **model weights** are gated under a separate license. An operator must accept Hugging Face access conditions with their own account before acquiring the weights. Never place HF tokens in git or Cursor prompts.

## Upstream code candidates (pin exact upstream commits and read licenses before use)
- `Google-Health/medgemma`: examples and tutorials, **not model weights**
- `medplum/medplum` or `hapifhir/hapi-fhir`: choose interoperability approach and test deployment licensing
- `synthetichealth/synthea`: synthetic patients for evaluation and demo
- `OHIF/Viewers`: DICOM viewer; use later for imaging UI
- `Project-MONAI/MONAI`: medical imaging framework; stage later
- `OHDSI/Atlas`, `cBioPortal/cbioportal`: later research and cohort modules

Keep upstream source clones outside the main repo under an isolated source checkout directory or use pinned submodules only after review; do not recursively vendor their trees into S3M-Core. Store the source URL, commit SHA, license, security checks, and integration rationale in a separate manifest.

## Phase-1 exit criteria
- Code isolated under `src/medical` with no changes to military inference routes.
- CI tests for strictly synthetic FHIR sample, clinical output schema, citations/provenance, no-treatment-order guard, missing data and denied role.
- Model and source registry listing exact repo IDs, version pins, licenses/access gates and quarantine prefixes.
- No real PHI access, real patient records, live GPU inference or clinical claims.
- Cursor-generated PR against `main` with test evidence and rollback notes.

## Official reference links (verify at execution)
- https://developers.google.com/health-ai-developer-foundations/medgemma/get-started
- https://huggingface.co/google/medgemma-2-E4B-it
- https://huggingface.co/google/medgemma-2-26B-A4B-it
- https://huggingface.co/google/cellgemma-e4b
