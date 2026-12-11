# MEDX upstream acquisition manifest v2 (MX-04)

**Purpose:** Register, pin, and licence-check new open-source components **before** any MEDX module imports or runs them. This document describes operator steps on the Hetzner staging host; CI does **not** clone upstream repositories.

## Catalog location

- Manifest: `configs/medical/medx_sources.yaml` → `upstream_acquisition_v2`
- SBOM emitter: `scripts/medical/upstream_sbom.py`
- Validation: `tests/medical/test_upstream_acquisition_v2.py`

Each component row includes `repo`, `purpose`, `licence`, `integration_mode` (`service` | `library` | `schema` | `reference`), `pinned_sha` (placeholder `PIN_ON_ACQUISITION` until recorded), and `security_review` (initially `pending`).

## Operator procedure (Hetzner — not run in CI)

1. Ensure base directory exists and is outside the public git tree:
   ```bash
   sudo mkdir -p /opt/S3M-MEDX/upstream-sources
   sudo chown "$USER" /opt/S3M-MEDX/upstream-sources
   cd /opt/S3M-MEDX/upstream-sources
   ```
2. For each `repo` in `upstream_acquisition_v2.components`, shallow-clone at admission time:
   ```bash
   git clone --depth 1 https://github.com/OWNER/REPO.git REPO
   cd REPO && git rev-parse HEAD
   ```
3. Record the full SHA in `medx_sources.yaml` (`pinned_sha` replaces `PIN_ON_ACQUISITION`). Commit on an operator branch; do not paste SHAs from unaudited mirrors.
4. At the same SHA, verify the SPDX licence (file headers, `LICENSE`, package metadata) matches the catalog `licence` field.
5. Run dependency and licence scans appropriate to `integration_mode` (e.g. `pip-audit` / `npm audit` / container scan for `service` images such as PharmCAT Docker).
6. Update `security_review` from `pending` to `passed` or `blocked` with notes in the deployment runbook — never enable runtime execution until MX admission gates approve the downstream prompt (MX-06, MX-11, etc.).
7. Emit an SBOM snapshot for the release artifact:
   ```bash
   python scripts/medical/upstream_sbom.py -o reports/medx_upstream_sbom_v2.json
   ```

## Data licences (not code)

Recorded under `upstream_acquisition_v2.data_license_notes`:

| Source | Licence | MEDX rule |
|--------|---------|-----------|
| Open Food Facts | ODbL (share-alike) | Live lookup only — never merge into MEDX DB |
| USDA FoodData Central | Public domain | Cache with attribution |
| ClinPGx data | CC BY-SA 4.0 | Cache with attribution; legal review before redistribution |
| CPIC | Verify at acquisition | Confirm terms at pinned SHA before CDS wiring (MX-17) |

## Prerequisites follow-up

MX-03 platform scaffolding (`platform_hooks.py`, `medical_router_registry.py`, `new_domain.py`, i18n and build_ledger directories) was **not** present on `main` at MX-04 implementation time. MX-04 does not implement MX-03; merge MX-03 before domain prompts assume those hooks.