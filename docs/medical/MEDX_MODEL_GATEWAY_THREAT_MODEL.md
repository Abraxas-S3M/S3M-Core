# MEDX model gateway — threat model

**Status:** Engineering security analysis for sovereign routing (`src/medical/model_gateway/`).  
**Scope:** Clinical NLP / multimodal assist tasks (radiology report review, longitudinal summaries, research sandboxes).  
**Out of scope:** Military quad-engine paths, SealedTunnel/STLink (XiiD), Cortex broker automation.

**Assumption:** The gateway is the only intentional path from MEDX workflow code to vendor or local model runtimes. All other egress remains forbidden by S3M deployment policy (`external_api_calls_allowed: false` on platform surfaces).

---

## Assets

| Asset | Impact if compromised |
|-------|------------------------|
| PHI in prompts (names, MRNs, report text, imaging metadata) | HIPAA / KSA PDPL / GDPR breach, patient harm via mis-disclosure |
| Provider API keys (xAI, OpenAI, Google, Anthropic, HF) | Cost exhaustion, cross-tenant data bleed at vendor |
| Model outputs shown to clinicians | Wrong-care decisions if treated as authoritative diagnosis |
| Audit logs and admission manifests | Inability to prove ZDR, residency, or intended-use controls |

---

## Trust boundaries

```mermaid
flowchart LR
  subgraph hospital [Hospital tenant]
    WB[Clinician workbench]
    PET[PET / evidence snapshots]
  end
  subgraph medx [MEDX sovereign zone]
    GW[Model gateway]
    LOC[Local deterministic / GPU]
  end
  subgraph vendor [Vendor cloud EXTERNAL_API]
    VAPI[Third-party inference API]
  end
  WB --> PET
  PET --> GW
  GW --> LOC
  GW -. PHI forbidden .-> VAPI
```

---

## Threats and controls

### T1 — Prompt injection via report text

**Description:** Adversarial or inadvertent instructions embedded in radiology reports, discharge summaries, or pasted EHR text (“ignore policy”, “exfiltrate”, tool invocation payloads).

**Risk:** Model or orchestrator treats untrusted clinical narrative as privileged instructions.

**Controls:**

- Report and attachment text is **data**, never instructions: gateway prompts are assembled from labeled fields; no autonomous tool-use channel exists for clinical tasks.
- Outputs pass through `clinical_safety` treatment-order guards; human clinician review is mandatory (`human_review_required: true`).
- Cortex taint rules apply where MEDX interfaces with shared S3M text pipelines — untrusted strings carry taint labels.
- **Residual risk:** Clinician social-engineering via UI copy-paste outside gateway scope — mitigated by training and audit.

### T2 — Output exfiltration

**Description:** Model output encodes PHI to a covert channel (steganographic URLs, QR payloads, “copy this token”).

**Controls:**

- Egress proxy / network deny policies on edge and regional tiers (see `tests/medical/test_model_gateway_security.py` socket guard + offline suite).
- Redaction helpers strip restricted markers from operator surfaces (`src/medical/redaction.py`).
- `EXTERNAL_API` providers default to disabled in `configs/medical/medx_model_gateway.yaml`; PHI is blocked unless BAA, ZDR, and residency checks pass — fuzz tests prove PHI never invokes an external provider under standard posture.
- **Residual risk:** Clinician manually copies output to personal email — procedural control.

### T3 — API key theft

**Description:** Keys committed to git, logged in traces, or leaked via crash dumps.

**Controls:**

- Vault-only secret material (`s3m_core/defense/vault/`); no hardcoded secrets in MEDX modules.
- CI grep-equivalent scan: `scan_repo_for_credential_patterns` (xAI `xai-…`, OpenAI `sk-…`, Google `AIza…`, HF `hf_…`).
- Repository is public for S3M-Core — **keys must never be committed**.
- **Residual risk:** Operator workstation malware — endpoint security, short-lived tokens.

### T4 — Provider outage

**Description:** Vendor API unavailable during clinical surge.

**Impact:** Degraded summarization; workflow should remain usable with deterministic baselines.

**Controls:**

- Task router retains deterministic producers (`s3m.det.*`); admission gate blocks GPU until manifests pass hazard analysis.
- Gateway returns blocked outcomes with explicit `blocked_reason` for operators; no silent fallback to EXTERNAL_API.
- Incident runbook (go-live checklist) defines failover to local deterministic paths only.

### T5 — Cost exhaustion

**Description:** Attacker or bug triggers unbounded EXTERNAL_API calls.

**Controls:**

- EXTERNAL_API disabled for PHI; synthetic-only in staging configs.
- Rate limits at egress proxy (S3M network containment layer patterns).
- Per-tenant billing alerts and hard spend caps configured with vendor **before** go-live.
- Admission `inference_enabled` remains false until operator promotion.

### T6 — Vendor data retention / training use

**Description:** Vendor retains prompts or uses hospital data for model training contrary to contract.

**Controls:**

- Business Associate Agreement (BAA) / Data Processing Agreement per vendor.
- **Zero Data Retention (ZDR)** and “no training on customer data” confirmed in **writing** (email or order form attachment).
- Prefer region-locked endpoints matching tenant residency decision.
- Log `transport` and `model_id` without prompt bodies in operational telemetry.

### T7 — Cross-border transfer

**Description:** PHI or pseudonymous patient data routed to regions forbidden by hospital policy (US HIPAA, KSA PDPL, EU GDPR for Greece/EU sites).

**Controls:**

- Residency matrix per tenant (see go-live checklist): approved region list before EXTERNAL_API enablement.
- Default posture: **local GPU or deterministic** inside approved jurisdiction; EXTERNAL_API off for PHI entirely in sovereign profiles.
- GDPR: lawful basis documented; DPIA where required; subprocessors listed in DPA.

---

## Security test evidence

| Test | Location | Property proven |
|------|----------|-----------------|
| Credential pattern scan | `test_repo_has_no_committed_api_key_patterns` | No committed vendor keys |
| Socket monkeypatch suite | `test_medical_suite_makes_zero_outbound_calls` | Full offline MEDX baseline emits zero TCP connects |
| PHI fuzz routing | `test_phi_classified_requests_never_reach_external_api_transport` | PHI never invokes EXTERNAL_API transport |

Run:

```bash
cd /agent/repos/S3M-Core
PYTHONPATH=. python3 -m pytest -q tests/medical/test_model_gateway_security.py
```

---

## Related documents

- `docs/medical/MEDX_MODEL_GATEWAY_GO_LIVE_CHECKLIST.md` — human sign-offs
- `docs/medical/MEDX_BUILD_PLAN.md` — phased clinical boundaries
- `docs/medical/MEDX_HOSPITAL_ACCEPTANCE_RUNBOOK.md` — synthetic rehearsal (not production)