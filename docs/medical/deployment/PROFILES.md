# MEDX deployment profiles (MX-42)

Deployment profiles encode **data region**, **egress allowlists**, **crypto minimums**,
**identity methods**, and **operational sinks** for MEDX API tiers. The active profile is
selected with `S3M_MEDX_DEPLOYMENT_PROFILE` (default `synthetic_demo`).

| Profile | Typical customer | Data region | Outbound posture |
|---------|------------------|-------------|------------------|
| `synthetic_demo` | Engineering, CI, synthetic demos | US | Public knowledge hosts + optional model vendor |
| `onprem_airgapped` | Disconnected hospital or field hospital | LOCAL | No outbound categories — DDIL bundles only |
| `us_gov_il4` | US government commercial cloud (IL4) | US_GOV | FIPS, private vLLM service, limited knowledge |
| `us_gov_il5` | US government high side (IL5) | US_GOV | FIPS, no public knowledge egress |
| `ksa_sovereign` | Saudi in-country sovereign | KSA | In-country internal model + notification hosts only |
| `eu_sovereign` | EU regional residency | EU | EU-internal services; SCC mechanisms for cross-border |

## Enforcement

- **Loader:** `src/medical/deployment/profile.py` validates internal consistency at load time.
- **Residency guard:** `src/medical/deployment/residency.py` runs before knowledge and model gateway HTTP.
- **Inference:** `inference_allowed` in the profile does **not** bypass `medx_inference_enabled()` or the ModelExecutionGate.

## Kubernetes

Use `deploy/medx/helm/` with `values-<profile>.yaml`. NetworkPolicies default-deny egress
except profile-listed hosts (operators must align CNI/DNS with their environment).

## Containers

Build the hardened API image from `docker/medx/Dockerfile`. See `docker/medx/HARDENING.md`
for assessor mapping notes.