"""Enqueue durable handoff jobs for FHIR pages committed by the staging connector."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.fhir.fixture_service import LocalFixtureFhirService
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.synthetic_case.service import SyntheticCaseService


def handoff_pages_from_staging_checkpoint(
    checkpoint: MedxFhirStagingCheckpointStore,
    *,
    fixture: LocalFixtureFhirService,
    case_service: SyntheticCaseService | None = None,
    process: bool = True,
) -> Dict[str, Any]:
    """Bridge committed staging pages into the cross-store handoff queue (idempotent)."""
    svc = case_service or SyntheticCaseService()
    outcomes: List[Dict[str, Any]] = []
    rows = checkpoint.list_committed_pages()
    for row in rows:
        page_id = str(row["page_id"])
        page = next((p for p in fixture.catalog.pages if p.page_id == page_id), None)
        if page is None:
            continue
        envelope = page.envelope
        out = svc.import_envelope(envelope, process_handoff=process)
        outcomes.append({"page_id": page_id, "intake_key": str(row["intake_key"]), "result": out})
    pending = svc._handoff.pending_count()
    return {"pages": len(outcomes), "outcomes": outcomes, "handoff_pending": pending}