#!/usr/bin/env bash
# MX-34 — start synthetic MEDX demo (fixture mode, inference off, no outbound network required).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

DATA_ROOT="${MEDX_DEMO_DATA:-$REPO_ROOT/data/medical/e2e_demo}"
mkdir -p "$DATA_ROOT"
DEMO_DB="$DATA_ROOT/workflow.sqlite3"

export S3M_MEDX_API_ENABLED=true
export S3M_MEDX_WORKFLOW_ENABLED=true
export S3M_MEDX_INFERENCE_ENABLED=false
export S3M_MEDX_DEMO_DB="$DEMO_DB"
export MEDX_WORKFLOW_DB_PATH="$DATA_ROOT/change_brief.sqlite3"
export PYTHONPATH="$REPO_ROOT"

echo "Seeding synthetic workflow database at $DEMO_DB ..."
python3 scripts/medical/seed_medx_demo.py --db "$DEMO_DB" --reset

export S3M_MEDX_MILITARY_DB="$DATA_ROOT/military.db"
export S3M_MEDX_RPM_DB="$DATA_ROOT/rpm.db"
export S3M_MEDX_PATIENT_INPUTS_DB="$DATA_ROOT/inputs.db"
export S3M_MEDX_REPORTS_DB="$DATA_ROOT/reports.db"
export S3M_MEDX_REMINDERS_DB="$DATA_ROOT/reminders.db"
export S3M_MEDX_ACCESS_LIFECYCLE_DB="$DATA_ROOT/lifecycle.db"
export S3M_MEDX_CONSENT_DB="$DATA_ROOT/consent.db"
export S3M_MEDX_PLATFORM_AUDIT_DB="$DATA_ROOT/audit.db"

echo "Running MX-34 journeys A–D (offline) ..."
python3 scripts/medical/run_e2e_journeys.py --db "$DEMO_DB"

HOST="${MEDX_DEMO_HOST:-127.0.0.1}"
PORT="${MEDX_DEMO_PORT:-8765}"

echo "Starting MEDX demo server on http://${HOST}:${PORT}/ (Ctrl+C to stop) ..."
exec python3 scripts/medical/run_medx_demo.py --host "$HOST" --port "$PORT" --db "$DEMO_DB"