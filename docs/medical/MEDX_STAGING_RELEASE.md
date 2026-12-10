# MEDX synthetic staging offline release (Prompt 32)

**Status:** Engineering staging — synthetic data only; not clinically validated; no hospital deployment.

## Scope

Packages the synthetic MEDX staging instance (fixtures, site policy YAML, dependency pins) as a reproducible offline release. **Engine binaries** (`medx_engines.yaml`), **shared deployment** (`medx_storage.yaml`, `docker/`), and **unrelated subsystems** stay outside the package; operators run application code from an S3M-Core checkout with `PYTHONPATH=.`.

## Build

```bash
cd /agent/repos/S3M-Core
export PYTHONPATH=.
python3 scripts/medical/medx_staging_release.py build --output dist/medx_staging_release
```

The release directory contains:

- `release_manifest.json` — commit, dependency versions, schema versions, fixture/policy digests, feature flags, upgrade path
- `release_manifest.sha256` — manifest integrity digest
- `operator_commands.json` — documented operator commands
- `payload/` — copied site policies and synthetic fixtures only

## Operator commands

```bash
REL=dist/medx_staging_release
STORE=data/medx_staging_release/site

python3 scripts/medical/medx_staging_release.py preflight --release-dir "$REL"
python3 scripts/medical/medx_staging_release.py install --release-dir "$REL" --store-dir "$STORE"
python3 scripts/medical/medx_staging_release.py launch --store-dir "$STORE"
python3 scripts/medical/medx_staging_release.py health --store-dir "$STORE"
python3 scripts/medical/medx_staging_release.py backup --store-dir "$STORE" --output backups/medx_staging.tgz
python3 scripts/medical/medx_staging_release.py restore --store-dir "$STORE" --archive backups/medx_staging.tgz
python3 scripts/medical/medx_staging_release.py upgrade --release-dir "$REL" --store-dir "$STORE"
python3 scripts/medical/medx_staging_release.py verify-recovery --store-dir "$STORE"
```

Preflight verifies manifest integrity against payload files, live site policy digest, required feature flags, and (for upgrades) supported release id and schema compatibility. **Fail closed:** incompatible schema or policy mismatch prints a stop message and does not replace usable store state.

## Upgrade path

| From | To |
|------|-----|
| `medx-staging-synthetic-0.9.0` | `medx-staging-synthetic-1.0.0` |

Prior store metadata lives in `STORE/staging_release_meta.json`. Schema versions may be lower than the release manifest; stores newer than the release are rejected.

## Verification battery

```bash
python3 scripts/medical/medx_staging_release.py exercise \
  --release-dir dist/medx_staging_release \
  --work-dir /tmp/medx_staging_exercise
```

Covers clean install, upgrade from representative 0.9.0 store, incompatible schema block, incomplete payload, policy digest mismatch, migration recovery, backup/restore, and stable identity checks (task id, finding id, evidence anchor, historical replay, paused connector `idle`).

## Tests

```bash
PYTHONPATH=. python3 -m pytest -q tests/medical/test_staging_release.py
```