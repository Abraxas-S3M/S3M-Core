# S3M Sovereign Nine — Acquisition Phase 1

Quarantine-only staging of nine official Hugging Face checkpoints into **Cloudflare R2 bucket `s3m-vault`**, under **`s3m-core-models/`**. Project Tigon buckets or prefixes are forbidden.

Le Chonk (Mistral Large 4) FP8/NVFP4 weights remain under the existing legacy quarantine prefix `mistral-le-chonk/`; acquisition reconciles R2 metadata before re-downloading.

## Starter kit layout

| Path | Purpose |
|------|---------|
| `configs/sovereign_nine/acquisition_catalog.yaml` | Nine pinned upstream repos, quarantine destinations, transfer priority |
| `src/acquisition/sovereign_nine/` | Catalog load, credential checks, HF preflight, multipart metadata probe |
| `scripts/acquisition/sovereign_nine_preflight.py` | Read-only preflight JSON report |
| `scripts/acquisition/sovereign_nine_multipart_probe.py` | Multipart upload of tiny manifest JSON (no weights) |

## Operator commands

```bash
# Offline / CI
PYTHONPATH=. pytest tests/acquisition/sovereign_nine tests/integrations/lechonk/test_r2_acquisition.py -q

# Read-only upstream + optional R2 Le Chonk inventory (requires S3M_STORAGE_* or R2_* env)
python scripts/acquisition/sovereign_nine_preflight.py

# Metadata multipart probe (offline emulation)
python scripts/acquisition/sovereign_nine_multipart_probe.py --emulated
```

## Full transfer order (after `ready_for_full_transfer`)

1. `gpt_oss_120b`
2. `mistral_small_4`
3. `devstral_2`

Remaining catalog models follow the same quarantine prefix pattern. **Do not enable inference, GPU workers, or production routing** until independent admission gates pass.