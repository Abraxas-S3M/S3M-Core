"""Shared Playwright fixtures for MEDX care episode browser acceptance."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Generator, List

import pytest

pytestmark = pytest.mark.slow

_REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def care_episode_release(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("care_episode_release")
    os.environ["PYTHONPATH"] = str(_REPO)
    from src.medical.care_episode_acceptance.bootstrap import bootstrap_isolated_release
    from src.medical.care_episode_acceptance.layout import CareEpisodeAcceptanceLayout
    from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout

    layout = CareEpisodeAcceptanceLayout(hospital=HospitalAcceptanceLayout(root))
    bootstrap_isolated_release(layout, run_hospital_api_rehearsal=False, operator_paused=True)
    return layout.demo_sqlite


@pytest.fixture(scope="session")
def medx_demo_server(care_episode_release: Path) -> Generator[str, None, None]:
    port = 18766
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(_REPO)
    env["S3M_MEDX_DEMO_DB"] = str(care_episode_release)
    env["MEDX_WORKFLOW_DB_PATH"] = str(care_episode_release.parent / "medx_change_brief.sqlite3")
    release_root = care_episode_release.parent.parent
    env["S3M_MEDX_FOLLOW_UP_DB"] = str(release_root / "care_episode_follow_up.db")
    env["S3M_MEDX_CASE_DB"] = str(release_root / "pet_workflow_stores" / "medx_case.db")
    env["MEDX_DB_PATH"] = str(release_root / "pet_workflow_stores" / "medx_persistence.db")
    env["S3M_MEDX_PROFILE_DB"] = str(release_root / "pet_workflow_stores" / "medx_patient_profile.db")
    env["S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB"] = str(
        release_root / "pet_workflow_stores" / "medx_fhir_staging_checkpoint.db"
    )
    env["S3M_MEDX_FHIR_STAGING_OPERATIONAL_STATUS"] = "paused"
    env["S3M_MEDX_PRECISION_UI_DB"] = str(release_root / "precision_ui_release.db")
    proc = subprocess.Popen(
        [
            sys.executable,
            str(_REPO / "scripts/medical/run_medx_demo.py"),
            "--db",
            str(care_episode_release),
            "--port",
            str(port),
        ],
        env=env,
        cwd=str(_REPO),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            import urllib.request

            with urllib.request.urlopen(f"{base}/medx-demo/", timeout=2) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.5)
    else:
        proc.kill()
        stderr = proc.stderr.read().decode() if proc.stderr else ""
        raise RuntimeError(f"MEDX demo server failed to start: {stderr}")
    yield base
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args: dict) -> dict:
    return {**browser_context_args, "locale": "en-US"}


@pytest.fixture(scope="session")
def acceptance_results() -> List[Dict[str, Any]]:
    """Shared across browser modules; care episode acceptance appends, report test reads last."""
    return []


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Report writer has no Playwright page fixture and must run after in-browser checks."""
    tail = [item for item in items if item.name == "test_write_browser_acceptance_report"]
    if not tail:
        return
    rest = [item for item in items if item.name != "test_write_browser_acceptance_report"]
    items[:] = rest + tail


pytest.importorskip("playwright")