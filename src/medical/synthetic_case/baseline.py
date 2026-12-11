"""
MEDX batch baseline gate (Prompt 30 handoff → Prompts 42–50).

Runs the demo06 cross-feature scenario plus reproducibility metadata: fixture digests,
feature-flag isolation, and fixture-only route separation on the shared API server.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from src.medical.synthetic_case.constants import FIXTURE_AMENDED, FIXTURE_ORIGINAL
from src.medical.synthetic_case.verification import (
    MedxCrossFeatureVerification,
    VerificationReport,
    VerificationStep,
    recorded_repo_state,
)

# Last merge-verified main for MEDX pilot + cross-feature integration (PR #520).
VERIFIED_MAIN_COMMIT = "b6797485cefc7101e6306dfbcaf317c782da024b"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def demo06_fixture_versions() -> Dict[str, str]:
    """Stable content digests for authoritative demo06 FHIR envelopes."""
    return {
        "demo06_original.envelope.json": _sha256_file(FIXTURE_ORIGINAL),
        "demo06_amended.envelope.json": _sha256_file(FIXTURE_AMENDED),
    }


def verify_medx_disable_isolation() -> VerificationStep:
    """
    Prove MEDX can be turned off independently and fixture demo routes stay off the shared app.
    """
    from src.api.server import app

    saved: Dict[str, str | None] = {
        "S3M_MEDX_API_ENABLED": os.environ.get("S3M_MEDX_API_ENABLED"),
        "S3M_MEDX_WORKFLOW_ENABLED": os.environ.get("S3M_MEDX_WORKFLOW_ENABLED"),
    }
    client = TestClient(app)
    detail: Dict[str, Any] = {}
    try:
        os.environ["S3M_MEDX_API_ENABLED"] = "false"
        detail["api_status_when_disabled"] = client.get("/api/medx/status").status_code

        os.environ["S3M_MEDX_API_ENABLED"] = "true"
        os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "false"
        detail["workflow_status_when_disabled"] = client.get("/api/medx/workflow/status").status_code

        os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
        detail["demo_seed_on_shared_server"] = client.post("/api/medx/workflow/demo/seed-demo").status_code

        from src.medical.workflow.demo_app import create_medx_demo_app

        demo_client = TestClient(create_medx_demo_app())
        detail["demo_seed_on_isolated_app"] = demo_client.post(
            "/api/medx/workflow/demo/seed-demo",
            headers={
                "X-Medx-Fixture-Actor": "demo-import",
                "X-Medx-Fixture-Token": "medx-synthetic-fixture-v1",
            },
            json={"patient_id": "synthetic-73475cb40a56"},
        ).status_code

        ok = (
            detail["api_status_when_disabled"] == 503
            and detail["workflow_status_when_disabled"] == 503
            and detail["demo_seed_on_shared_server"] in {404, 405}
            and detail["demo_seed_on_isolated_app"] == 200
        )
    finally:
        for key, val in saved.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val

    return VerificationStep("medx_feature_flags_and_fixture_isolation", ok, detail)


@dataclass
class BatchBaselineReport:
    passed: bool
    cross_feature: VerificationReport
    fixture_versions: Dict[str, str]
    verified_main_commit: str
    extra_steps: List[VerificationStep] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        cross = self.cross_feature.to_dict()
        cross["repo"]["verified_main_commit"] = self.verified_main_commit
        cross["fixture_versions"] = dict(self.fixture_versions)
        cross["steps"].extend(
            [{"name": s.name, "ok": s.ok, **({"detail": s.detail} if s.detail else {})} for s in self.extra_steps]
        )
        cross["passed"] = self.passed
        return cross


class MedxBatchBaseline:
    """Authoritative demo06 flow plus batch reproducibility gates."""

    def run(self) -> BatchBaselineReport:
        isolation = verify_medx_disable_isolation()
        cross = MedxCrossFeatureVerification().run()
        passed = cross.passed and isolation.ok
        return BatchBaselineReport(
            passed=passed,
            cross_feature=cross,
            fixture_versions=demo06_fixture_versions(),
            verified_main_commit=VERIFIED_MAIN_COMMIT,
            extra_steps=[isolation],
        )