#!/usr/bin/env bash
# Operator example — download public vocabulary releases into gitignored bulk storage.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
DEST="${ROOT}/data/medical/knowledge_bulk"
mkdir -p "${DEST}"
echo "Place operator-downloaded MeSH/HPO/ICD bulk files in ${DEST} and write manifest.sha256.json"
echo "Tests use fixtures/medical/terminology/offline_packs/ only."