# MEDX container hardening map (MX-42)

This document maps `docker/medx/Dockerfile` choices to commonly cited container
hardening guidance. It is an **assessor mapping**, not a compliance attestation.

| Control theme | Implementation | Reference mapping |
|---------------|----------------|-------------------|
| Minimal attack surface | Multi-stage build; runtime is `distroless/python3-debian12:nonroot` (no shell, no package manager) | DISA Container SRG — application container images (minimal software) |
| Non-privileged execution | `USER nonroot:nonroot` | CIS Docker Benchmark 4.1 — non-root user |
| Immutable root filesystem | Distroless runtime with application copied at build; operators mount writable volumes for `data/medical/` only | CIS Docker Benchmark 5.15 — read-only root where feasible |
| Pinned base images | Builder and runtime `FROM` lines use digest placeholders (`__MEDX_*_DIGEST__`) filled in release promotion | CIS Docker Benchmark 4.2 — image provenance |
| No remote ADD | Only `COPY` from build context | CIS Docker Benchmark 4.9 — avoid ADD with remote URLs |
| Health signalling | `HEALTHCHECK` probes `/health` on loopback | DISA Container SRG — health check endpoint |
| Supply-chain metadata | OCI labels (`org.opencontainers.image.*`, `io.abraxas.medx.*`) | NIST SP 800-190 — image metadata |
| Network posture | Helm chart default-deny `NetworkPolicy` egress aligned with deployment profile hosts | DISA Container SRG — network segmentation |
| Secrets | Chart references external secrets (`ExternalSecret`) — no credentials in image layers | CIS Kubernetes Benchmark 5.4 |

## Operator notes

- Replace digest placeholders before production builds; record digests in the air-gap manifest (`scripts/medical/build_airgap_bundle.py`).
- Set `S3M_MEDX_DEPLOYMENT_PROFILE` to the customer profile (`configs/medical/deployment_profiles/`).
- Cluster operators must enable encrypted volumes for SQLite stores under `data/medical/` (chart values document the requirement).