# MEDX model gateway — go-live checklist (human sign-offs)

**Purpose:** Gate production enablement of model inference and optional vendor APIs.  
**Not automated:** Each item requires a named approver, date, and evidence link or ticket.  
**Code cannot substitute** for these signatures — CI only proves technical preconditions (see threat model tests).

---

## How to use this checklist

1. Complete all **Blocking** items before `admission.inference_enabled` is set true for any clinical model manifest.
2. Store signed PDFs or ticket URLs in the hospital’s compliance vault (not in public GitHub).
3. Re-run `pytest tests/medical/test_model_gateway_security.py` on the release tag and attach the CI log to the change record.

---

## Blocking sign-offs

| # | Item | Approver role | Evidence required | Sign-off (name / date) |
|---|------|---------------|-------------------|-------------------------|
| G1 | **BAA executed** with each inference vendor (cloud LLM, hosting, logging) | Privacy / Legal | Executed BAA PDF; subprocessor list | |
| G2 | **ZDR confirmed in writing** — zero retention of prompts/completions; no training on customer data | Privacy + Vendor account team | Vendor email or order schedule citing ZDR | |
| G3 | **Data residency approved per tenant** (US, KSA, EU/Greece as applicable) | CISO + Hospital DPO | Residency matrix; approved endpoint regions | |
| G4 | **Prices re-verified** — per-token/image caps, alert thresholds, hard spend stops | Finance + Engineering lead | Vendor console screenshot or quote ID | |
| G5 | **Eval scorecard reviewed by a radiologist** (or qualified imaging physician for imaging tasks) | Medical director / Radiology QA | Signed scorecard JSON + attestation memo | |
| G6 | **Intended-use statement per task** aligned with FDA CDS guidance (US) / SFDA framework (KSA) as applicable | Regulatory + Clinical | One-pager per task_id (e.g. summarize amended report = triage support, not autonomous diagnosis) | |
| G7 | **Incident runbook** — provider outage, key compromise, suspected PHI egress, admission rollback | Security operations | Linked runbook version; on-call rotation named | |

---

## Technical preconditions (engineering)

| # | Item | Verification |
|---|------|--------------|
| T1 | No API keys in repository | `test_repo_has_no_committed_api_key_patterns` |
| T2 | Offline MEDX suite has zero outbound TCP | `test_medical_suite_makes_zero_outbound_calls` |
| T3 | PHI cannot reach EXTERNAL_API transport | `test_phi_classified_requests_never_reach_external_api_transport` |
| T4 | Model admission manifests signed; `inference_enabled` only after hazard analysis | `src/medical/admission.py` + manifest review |
| T5 | `S3M_MEDX_INFERENCE_ENABLED` rollout documented with rollback | Change ticket |

---

## Intended-use statement template (per task)

Copy one block per `task_id` in the specialist router registry.

```
Task ID:
Clinical audience:
Input modalities:
Output type (summary / differential suggestions / citations only):
What the software does NOT do (no autonomous diagnosis, no prescriptions, no orders):
Known failure modes and human override:
Model version(s) and change control:
Regulatory framing (e.g. FDA CDS non-device CLINICAL DECISION SUPPORT):
SFDA / local filing reference (if required):
Approving clinician name / date:
```

---

## Incident runbook outline (G7 attachment)

1. **Detect** — egress alarm, credential scan failure, vendor anomaly alert, clinician report.  
2. **Contain** — set `S3M_MEDX_INFERENCE_ENABLED=false`; revoke vendor keys in vault; block EXTERNAL_API at gateway config.  
3. **Eradicate** — rotate keys; patch manifest; redeploy admission deny for affected `model_id`.  
4. **Recover** — deterministic producers only until eval re-run passes.  
5. **Notify** — Privacy officer within policy window; breach assessment per HIPAA / PDPL / GDPR.  
6. **Post-incident** — update threat model section T2/T3/T5; add eval case to silent pilot harness.

---

## Post-go-live (30-day)

| Item | Owner |
|------|-------|
| Review vendor invoice vs. T4 caps | Finance |
| Sample audit of gateway logs (no prompt bodies) | Security |
| Clinician feedback on false positives / safety guards | Medical director |
| Reconfirm ZDR still in effect after vendor policy updates | Privacy |

---

**Related:** `docs/medical/MEDX_MODEL_GATEWAY_THREAT_MODEL.md`