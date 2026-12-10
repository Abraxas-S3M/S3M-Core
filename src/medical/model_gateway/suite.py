"""Offline MEDX suite exercise — used with socket guards to prove zero outbound egress."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.model_gateway.gateway import MedxModelGateway
from src.medical.model_gateway.models import DataClassification, GatewayInvokeRequest, TransportKind
from src.medical.orchestrator import MedxOrchestrator
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.baseline import MedxBatchBaseline
from src.medical.synthetic_case.service import get_synthetic_case_service


def configure_isolated_medx_dbs(root: Path) -> None:
    """Point MEDX stores at temp SQLite paths for reproducible offline verification."""
    root.mkdir(parents=True, exist_ok=True)
    os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
    os.environ["S3M_MEDX_API_ENABLED"] = "true"
    os.environ["S3M_MEDX_PROFILE_DB"] = str(root / "profile.db")
    os.environ["S3M_MEDX_FHIR_INTAKE_DB"] = str(root / "fhir_intake.db")
    os.environ["S3M_MEDX_FOLLOW_UP_DB"] = str(root / "follow_up.db")
    os.environ["S3M_MEDX_CASE_DB"] = str(root / "case.db")
    os.environ["MEDX_DB_PATH"] = str(root / "persistence.db")
    os.environ["MEDX_WORKFLOW_DB_PATH"] = str(root / "change_brief.db")
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]


def run_medical_suite_offline_exercise(db_root: Path) -> Dict[str, Any]:
    """
    Run authoritative MEDX verification paths without external network.

    Includes demo06 cross-feature baseline, orchestrator views, and local gateway invoke.
    """
    configure_isolated_medx_dbs(db_root)
    steps: List[Dict[str, Any]] = []

    baseline = MedxBatchBaseline().run()
    steps.append(
        {
            "name": "medx_batch_baseline",
            "passed": baseline.passed,
        }
    )
    if not baseline.passed:
        return {"passed": False, "steps": steps}

    orchestrator = MedxOrchestrator()
    status = orchestrator.status()
    steps.append({"name": "orchestrator_status", "passed": status.get("domain") == "medx"})
    patient = orchestrator.patient_360(seed=42, role="medx_demo")
    steps.append({"name": "patient_360_synthetic", "passed": "error" not in patient})
    preflight = orchestrator.preflight(skip_r2=True)
    steps.append({"name": "acquisition_preflight_offline", "passed": bool(preflight.get("stage"))})

    gateway = MedxModelGateway()
    local = gateway.invoke(
        GatewayInvokeRequest(
            task_id="radiology_report_summarize",
            model_id="s3m.det.summarize_amended_report",
            classification=DataClassification.SYNTHETIC,
            transport=TransportKind.LOCAL_DETERMINISTIC,
            prompt_text="SYNTHETIC impression only.",
        )
    )
    steps.append({"name": "gateway_local_deterministic", "passed": local.outcome == "completed"})

    passed = all(s.get("passed") for s in steps)
    return {"passed": passed, "steps": steps}