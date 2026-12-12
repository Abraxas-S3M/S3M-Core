# MEDX supply chain (MX-39)

Synthetic engineering evidence for FDA cyber-device SBOM expectations, hospital security reviews, and merge-time dependency governance. No secrets or PHI belong in this tree.

## Dependency lockfile

MEDX runtime wheels are declared in `requirements-medx.in` (API stack + governed HTTP clients). Hash-pinned output:

```bash
python3 -m pip install pip-tools
python3 -m piptools compile --generate-hashes --allow-unsafe \
  requirements-medx.in -o requirements-medx.lock
```

Install exactly what CI audits:

```bash
python3 -m pip install --require-hashes -r requirements-medx.lock
```

Re-run compile after any `.in` change, commit both files, and let `.github/workflows/medx-supply-chain.yml` regenerate the CycloneDX SBOM.

Optional offline cache when PyPI omits licence fields:

```bash
python3 -m pip install --require-hashes -r requirements-medx.lock
python3 -m pip install pip-licenses
python3 scripts/medical/refresh_medx_license_cache.py
```

Commit `configs/medical/medx_pypi_license_cache.yaml` when the lockfile changes.

## SBOM generation (local)

```bash
python3 -m pip install cyclonedx-bom pip-audit
python3 -m cyclonedx_py requirements requirements-medx.lock -o /tmp/medx-sbom.json --of JSON
```

When MX-42 publishes a MEDX container image, CI optionally runs Syft on that image and uploads a second artifact (`medx-image-sbom.json`).

## Policy gates

| Gate | Config | Evaluator |
|------|--------|-----------|
| Licence | `configs/medical/licence_policy.yaml` | `scripts/medical/supply_chain_gate.py licence` |
| Vulnerabilities | `configs/medical/vuln_allowlist.yaml` + `requirements-medx.lock` | `pip-audit` then `supply_chain_gate.py pip-audit` |

ODbL (Open Food Facts) and CC BY-SA (ClinPGx fixtures) are **data** licences in `licence_policy.yaml` — they do not approve GPL-linked wheels.

## Signing (main and tags only)

The `sign-provenance` job in `medx-supply-chain.yml` uses keyless Sigstore cosign on the SBOM artifact and SLSA provenance via `slsa-framework/slsa-github-generator`. PR workflows never request `id-token` signing permissions.

## Vulnerability exceptions

Each `configs/medical/vuln_allowlist.yaml` entry requires `id`, `reason`, `owner`, and `expires` (`YYYY-MM-DD`). Expired rows fail CI even when pip-audit is clean.