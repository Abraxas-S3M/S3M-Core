# S3M Sovereign Nine — Active Engine Integration (Phase 3 Prep)

Sovereign Nine is an **active multi-model engine architecture** with a defined path from vault quarantine to versioned approved/runtime tiers and Cortex-ready registry entries. **Project Tigon remains separate** — `project-tigon` / `tigon` prefixes are forbidden in acquisition destinations.

**This phase does not** modify `/opt/s3m`, launch GPU workloads, or enable live Cortex inference. Fleet gates stay closed until operator sign-off.

## Architecture correction summary

| Requirement | Implementation |
|---------------|----------------|
| Tigon isolated | Catalog `forbidden_destination_names`; transfer safety unchanged |
| Acquisition → active pathway | `src/acquisition/sovereign_nine/active/` + vault tiers `03-approved` / `04-runtime` |
| Preserve quarantine originals | `preserve_quarantine_original`; `01-quarantine-original/` never overwritten |
| Versioned active storage | `vault_layout.approved_version_prefix` / `runtime_version_prefix` |
| GPU + runtime matrix | `configs/sovereign_nine/gpu_deployment_profiles.yaml` |
| Priority integrations | GPT-OSS 120B, Mistral Small 4, Nemotron 3 Super, Grok-1 (metadata) |
| Allied (outside core nine) | Devstral 2 — vault preserved; active path after approval |
| S3M + Cortex routing | `configs/sovereign_nine/cortex_routing_map.yaml` + `src/integrations/sovereign_nine/` |
| License / integrity / runtime approval | `active/gates.py`, `active/pathway.py` (fail-closed) |
| Registry | `configs/engines.yaml` sovereign_* engines (quarantine), `model_admission_registry.yaml` v2 |

## Vault layout

```
s3m-core-models/
  00-manifests/
  01-quarantine-original/{slug}/   # immutable acquisition evidence
  02-security-reports/
  03-approved/{slug}/{version}/    # promoted copies
  04-runtime/{slug}/{version}/     # GPU deployment configs + health specs
  05-evaluation-results/
```

Le Chonk remains at `mistral-le-chonk/` (integrity-only family).

## Admission → pathway stages

Acquisition states (`admission_states.py`) map to pathway stages:

`quarantine_original` → `integrity_verified` → `security_approved` → `approved_vault` → `runtime_staged` → `inference_ready`

`evaluate_pathway_readiness()` returns blockers until integrity, security, license, runtime approval, and `engines.yaml` admission pass.

## Fleet gates (default off)

| Gate | Config / env |
|------|----------------|
| Inference | `inference_activation_gate: true` in YAML + `S3M_SOVEREIGN_NINE_INFERENCE_ENABLED` |
| Routing | `S3M_SOVEREIGN_NINE_ROUTING_ENABLED` + Cortex `ModelAdmissionGate` |

## Operator readiness report (read-only)

```bash
PYTHONPATH=. python scripts/acquisition/sovereign_nine_active_readiness.py \
  --output reports/sovereign_nine_active_readiness.json
```

## Tests

```bash
PYTHONPATH=. pytest tests/acquisition/sovereign_nine tests/integrations/sovereign_nine -q
```

## Next operator steps (post-merge, not automated here)

1. Complete R2 transfers + checksum manifests for priority models.
2. Advance acquisition states through `INTEGRITY_VERIFIED` / `SECURITY_APPROVED` with isolated validation.
3. Sign Cortex admission manifests for `sovereign_*` engines in `configs/engines.yaml`.
4. Set `runtime_approval: operator_approved` per model after GPU stack verification.
5. Only then arm `S3M_SOVEREIGN_NINE_*` env flags on staging nodes — never on production without change control.