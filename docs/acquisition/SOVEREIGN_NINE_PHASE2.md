# S3M Sovereign Nine — Acquisition Phase 2

Quarantine-only acquisition for **nine frontier model families** (~4T aggregate parameters) into **Cloudflare R2 `s3m-vault`**, under **`s3m-core-models/`**. Le Chonk FP8/NVFP4 remains at **`mistral-le-chonk/`** (not re-downloaded). **No inference, GPU workers, or Cortex routing** are enabled by this phase.

## Nine-model inventory (distinct families)

| # | Model | Publisher | Official HF repo | Native precision | Quarantine prefix |
|---|--------|-----------|------------------|------------------|-------------------|
| 1 | Mistral Large 4 Le Chonk | Mistral AI | `mistralai/Mistral-Large-4-1T-A52B` (+ NVFP4 repo) | FP8 + NVFP4 on R2 | `mistral-le-chonk/` (existing) |
| 2 | Meta Muse Spark Open | Meta | `meta-models/Muse-Spark-Open-816B-A42B` | BF16 | `s3m-core-models/01-quarantine-original/muse-spark-open/` |
| 3 | LG K-EXAONE 2.0 | LG AI Research | `LGAI-EXAONE/K-EXAONE-2.0-750B-A37B` | BF16 | `.../k-exaone-2/` |
| 4 | NVIDIA Nemotron 3 Ultra | NVIDIA | `nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B-BF16` | BF16 | `.../nemotron-3-ultra/` |
| 5 | Meta Llama 4 Maverick | Meta | `meta-llama/Llama-4-Maverick-17B-128E` | BF16 | `.../llama-4-maverick/` |
| 6 | Mistral Devstral 2 | Mistral AI | `mistralai/Devstral-2-123B-Instruct-2512` @ `9e1ea36ef022e0eeee598f0edbd27a54b8e09334` | FP8 + BF16 (mixed) | `.../devstral-2/` |
| 7 | NVIDIA Nemotron 3 Super | NVIDIA | `nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-BF16` | BF16 | `.../nemotron-3-super/` |
| 8 | Mistral Small 4 | Mistral AI | `mistralai/Mistral-Small-4-119B-2603` @ `7ecb947bde3885a67436a956c76681660eb32456` | FP8 + BF16 (mixed) | `.../mistral-small-4/` |
| 9 | OpenAI GPT-OSS 120B | OpenAI | `openai/gpt-oss-120b` @ `b5c939de8f754692c1647ca79fbf85e8c1e70f8a` | MXFP4 | `.../gpt-oss-120b/` |

Transfer priority: GPT-OSS → Small 4 → Devstral 2 → Nemotron Super → Llama 4 Maverick → Nemotron Ultra → K-EXAONE → Muse Spark → Le Chonk integrity (no weight re-fetch).

## Vault layout

```
s3m-core-models/
  00-manifests/
  01-quarantine-original/{model-slug}/
  02-security-reports/
  03-approved/
  04-runtime/
  05-evaluation-results/
```

Forbidden: any `project-tigon/` prefix.

## Admission states (separate from inference)

`READY_FOR_ACQUISITION` → `TRANSFER_IN_PROGRESS` → `TRANSFER_COMPLETE` → `INTEGRITY_VERIFIED` → `SECURITY_APPROVED` → `READY_FOR_INFERENCE`

Le Chonk metadata match alone stays below `INTEGRITY_VERIFIED` until streaming SHA-256 audit.

## Code map

| Path | Role |
|------|------|
| `configs/sovereign_nine/acquisition_catalog.yaml` | Nine families, repos, precision, R2 slugs |
| `configs/sovereign_nine/model_admission_registry.yaml` | Cortex-ready metadata (**inactive**) |
| `src/acquisition/sovereign_nine/checkpoint_layout.py` | One complete checkpoint layout per repo |
| `src/acquisition/sovereign_nine/transfer/` | Journal, HF stream, multipart R2 upload, engine |
| `scripts/acquisition/sovereign_nine_preflight.py` | Read-only JSON report |
| `scripts/acquisition/sovereign_nine_transfer.py` | Operator-triggered transfer |
| `scripts/acquisition/sovereign_nine_multipart_probe.py` | Small-file multipart test |

## Test results (automated)

| Area | Result |
|------|--------|
| Catalog nine-family validation | **PASS** (offline pytest) |
| Checkpoint layout selection | **PASS** (offline pytest) |
| HF preflight (stub) | **PASS** (offline pytest) |
| Transfer journal + emulated multipart stream | **PASS** (offline pytest) |
| R2 checksum manifests (no `PutObjectTagging`) + HTTP 206 range gate | **PASS** (offline pytest) |
| Live HF upstream metadata | **NOT TESTED** in CI (requires token/network) |
| Live R2 multipart against Cloudflare | **NOT TESTED** in CI (Hetzner operator step) |
| Full-weight GPT-OSS transfer | **NOT RUN** (blocked until operator command) |

## Hetzner operator commands (copy/paste)

Run on **`s3m-core-01`** using an isolated checkout — **do not** `git reset --hard` or `git clean` on `/opt/s3m`.

```bash
# 1) Isolated checkout
sudo mkdir -p /opt/s3m-acquisition/repo
sudo chown "$USER":"$USER" /opt/s3m-acquisition
cd /opt/s3m-acquisition
if [ ! -d repo/.git ]; then
  git clone https://github.com/Abraxas-S3M/S3M-Core.git repo
fi
cd repo
git fetch origin cursor/sovereign-nine-phase2-fdc5
git checkout cursor/sovereign-nine-phase2-fdc5

# 2) Python venv (isolated)
python3.11 -m venv /opt/s3m-acquisition/venv
source /opt/s3m-acquisition/venv/bin/activate
pip install -U pip
pip install -r configs/sovereign_nine/acquisition-requirements.txt
pip install -e .

# 3) Credentials (never print values)
set -a
source /opt/s3m/.env.r2
set +a
export HF_TOKEN="${HF_TOKEN:-}"   # required for gated Meta models

# 4) Read-only preflight
cd /opt/s3m-acquisition/repo
PYTHONPATH=. python scripts/acquisition/sovereign_nine_preflight.py \
  --output /opt/s3m-acquisition/reports/preflight.json

# 5) Small multipart probe (temporary prefix only)
PYTHONPATH=. python scripts/acquisition/sovereign_nine_multipart_probe.py \
  --output /opt/s3m-acquisition/reports/multipart_probe.json
# Then delete only objects under s3m-core-models/00-manifests/_multipart_probe_tests/

# 6) GPT-OSS 120B transfer (ONLY after explicit operator approval)
PYTHONPATH=. python scripts/acquisition/sovereign_nine_transfer.py \
  --model-id gpt_oss_120b \
  --journal /opt/s3m-acquisition/journals/gpt_oss_120b.json \
  --output /opt/s3m-acquisition/reports/transfer_gpt_oss_120b.json

# 7) Progress
python -c 'import json;print(json.load(open("/opt/s3m-acquisition/journals/gpt_oss_120b.json"))["files"])'

# 8) Resume after interrupt — re-run the same transfer command (journal retains multipart upload_id + parts)

# 9) Verify journal
PYTHONPATH=. python -c "
from pathlib import Path
from src.storage.object_storage import ObjectStorageConnector
from src.acquisition.sovereign_nine.transfer.verify import verify_journal_files
print(verify_journal_files(Path('/opt/s3m-acquisition/journals/gpt_oss_120b.json'), connector=ObjectStorageConnector.from_env()))
"
```

## Le Chonk integrity (no re-download)

1. Preflight calls existing `reconcile_le_chonk_r2` (metadata + inventory JSON).
2. `lechonk_integrity.py` documents streaming SHA-256 over R2 objects in bounded chunks.
3. Admission stays `TRANSFER_COMPLETE` until byte verification completes.

## Phase 2.1 reliability checkout (Hetzner)

```bash
cd /opt/s3m-acquisition/repo
git fetch origin main
git checkout main && git pull origin main
git fetch origin cursor/sovereign-nine-transfer-reliability-604b
git checkout cursor/sovereign-nine-transfer-reliability-604b

source /opt/s3m-acquisition/venv/bin/activate
pip install -r configs/sovereign_nine/acquisition-requirements.txt
PYTHONPATH=. python3 -m pytest tests/acquisition/sovereign_nine -q

# Safe live multipart test (tiny JSON only; no weights)
set -a && source /opt/s3m/.env.r2 && set +a
PYTHONPATH=. python scripts/acquisition/sovereign_nine_multipart_probe.py \
  --output /opt/s3m-acquisition/reports/multipart_probe_post_2_1.json
```

## Phase 2.2 R2 compatibility checkout (Hetzner)

Cloudflare R2 does not implement `PutObjectTagging`. Verified SHA-256 digests live in the **transfer journal** and **`s3m-core-models/00-manifests/checksums-{model_id}.json`** on R2. Skips and overwrite protection use readback hashing, never object tags or multipart ETags.

```bash
cd /opt/s3m-acquisition/repo
git fetch origin main && git checkout main && git pull origin main
git fetch origin cursor/sovereign-nine-r2-compat-9ac8
git checkout cursor/sovereign-nine-r2-compat-9ac8

source /opt/s3m-acquisition/venv/bin/activate
pip install -r configs/sovereign_nine/acquisition-requirements.txt
PYTHONPATH=. python3 -m pytest tests/acquisition/sovereign_nine -q

set -a && source /opt/s3m/.env.r2 && set +a
PYTHONPATH=. python scripts/acquisition/sovereign_nine_multipart_probe.py \
  --output /opt/s3m-acquisition/reports/multipart_probe_post_2_2.json
```

## Mistral Small 4 preflight checkout (Hetzner)

After merging the Mistral Small 4 correction PR onto `main`:

```bash
cd /opt/s3m-acquisition/repo
git fetch origin main && git checkout main && git pull origin main

source /opt/s3m-acquisition/venv/bin/activate
pip install -r configs/sovereign_nine/acquisition-requirements.txt
PYTHONPATH=. python3 -m pytest tests/acquisition/sovereign_nine -q

set -a && source /opt/s3m/.env.r2 && set +a
export HF_TOKEN=…   # optional for this public repo; required for gated Meta families
PYTHONPATH=. python scripts/acquisition/sovereign_nine_preflight.py \
  --output /opt/s3m-acquisition/reports/sovereign_nine_preflight_post_mistral_small_4.json

# Expect mistral_small_4: verified=true, weight_shard_count=3, license_provenance.evidence_source=huggingface_model_card
# Quarantine destination: s3m-core-models/01-quarantine-original/mistral-small-4/
```

Do **not** run `sovereign_nine_transfer.py` for Mistral Small 4 until operator approval after a clean live preflight.

## Devstral 2 preflight checkout (Hetzner)

After merging the Devstral 2 correction PR onto `main`:

```bash
cd /opt/s3m-acquisition/repo
git fetch origin main && git checkout main && git pull origin main

source /opt/s3m-acquisition/venv/bin/activate
pip install -r configs/sovereign_nine/acquisition-requirements.txt
PYTHONPATH=. python3 -m pytest tests/acquisition/sovereign_nine -q

set -a && source /opt/s3m/.env.r2 && set +a
export HF_TOKEN=…   # optional for this public repo
PYTHONPATH=. python scripts/acquisition/sovereign_nine_preflight.py \
  --output /opt/s3m-acquisition/reports/sovereign_nine_preflight_post_devstral_2.json

# Expect devstral_2: verified=true, weight_shard_count=27, supporting_file_count=12,
# native_precision=fp8_bf16_mixed, license_provenance.spdx_id=other (separate admission review).
# Publisher CHAT_SYSTEM_PROMPT.txt and VIBE_SYSTEM_PROMPT.txt are quarantine archives only — not Cortex prompts.
# Quarantine destination: s3m-core-models/01-quarantine-original/devstral-2/
```

Do **not** run `sovereign_nine_transfer.py` for Devstral 2 until operator approval after a clean live preflight.

## What remains before first production transfer

1. Merge Phase 2.2 R2 compatibility PR and deploy checkout on Hetzner.
2. Run live preflight with `S3M_STORAGE_*` + `HF_TOKEN` for gated Meta repos.
3. Run multipart probe on R2; delete only `_multipart_probe_tests` keys.
4. Operator approval, then `sovereign_nine_transfer.py --model-id gpt_oss_120b`.