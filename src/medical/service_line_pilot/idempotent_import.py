"""Post-recovery idempotent import probe — must not fork obligations or handoff rows."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.fhir.intake import import_fhir_bundle_envelope, load_fixture_envelope
from src.medical.fhir.store import get_intake_store
from src.medical.synthetic_case.constants import FIXTURE_ORIGINAL
from src.medical.synthetic_case.service import SyntheticCaseService


def duplicate_import_after_recovery(case: SyntheticCaseService) -> Dict[str, Any]:
    """Replay the same authorized bundle after recovery; intake must idempotent-replay."""
    store = get_intake_store()
    env = load_fixture_envelope(str(FIXTURE_ORIGINAL))
    second = import_fhir_bundle_envelope(env, store=store)
    processed = case.process_pending_handoffs()
    status = str(second.status)
    return {
        "second_import_status": status,
        "idempotent_replay": bool(getattr(second, "idempotent_replay", False)),
        "handoff_processed": processed,
    }