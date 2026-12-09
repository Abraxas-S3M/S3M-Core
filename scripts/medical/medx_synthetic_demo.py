#!/usr/bin/env python3
"""Run MEDX synthetic checkpoint: FHIR intake → brief → producer fixture → replay."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.ingestion.pipeline import ingest_fhir_delivery
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.workflow.checkpoint_service import run_deterministic_producer_fixture
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def main() -> int:
    parser = argparse.ArgumentParser(description="MEDX synthetic checkpoint demo (local SQLite).")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--tenant", default="demo-tenant")
    parser.add_argument("--db", default=os.environ.get("MEDX_DB_PATH", "data/medx_workflow.db"))
    parser.add_argument("--fresh", action="store_true", help="Delete DB before run")
    args = parser.parse_args()

    db = Path(args.db)
    clear_medx_store_singleton()
    if args.fresh:
        db.unlink(missing_ok=True)

    store = MedxPersistenceStore(db)
    synth = generate_synthetic_bundle(args.seed)
    ingest = ingest_fhir_delivery(
        store,
        tenant_id=args.tenant,
        source_id="synthea",
        delivery_id=f"demo-delivery-{args.seed}",
        opaque_revision="demo-rev-1",
        bundle=synth.bundle,
        revision_seq=1,
    )
    principal = MedxWorkflowPrincipal(
        actor_id="demo-clinician",
        tenant_id=args.tenant,
        capabilities=frozenset(
            {
                MedxCapability.READ,
                MedxCapability.REVIEW,
                MedxCapability.ASSIGNMENT,
                MedxCapability.IMPORT,
            }
        ),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"synthea", "*"}),
        auth_source="demo_script",
    )
    producer = run_deterministic_producer_fixture(principal=principal, store=store, seed=args.seed)
    print(
        json.dumps(
            {
                "ingest": ingest.to_dict(),
                "producer": producer,
                "schema_version": store.schema_version(),
            },
            indent=2,
        )
    )
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())