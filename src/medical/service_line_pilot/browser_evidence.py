"""Browser acceptance smoke for simulated EHR and hospital workbench static routes."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi.testclient import TestClient

from src.medical.workflow.demo_app import create_medx_demo_app


def capture_browser_acceptance() -> Dict[str, Any]:
    """Mission: prove demo URLs resolve without starting a separate long-lived server in CI."""
    client = TestClient(create_medx_demo_app())
    routes: List[Dict[str, Any]] = []
    for path in (
        "/medx-demo/",
        "/medx-hospital-ehr/",
        "/medx-hospital-workbench/",
    ):
        resp = client.get(path)
        routes.append({"path": path, "status_code": resp.status_code, "ok": resp.status_code == 200})
    launch_status = client.get("/api/medx/workflow/hospital-launch/demo/status")
    routes.append(
        {
            "path": "/api/medx/workflow/hospital-launch/demo/status",
            "status_code": launch_status.status_code,
            "ok": launch_status.status_code == 200,
        }
    )
    passed = sum(1 for r in routes if r["ok"])
    return {
        "browser_acceptance_schema": "medx.service_line_browser_acceptance.v1",
        "demo_urls": {
            "fixture_demo": "http://127.0.0.1:8765/medx-demo/",
            "simulated_ehr": "http://127.0.0.1:8765/medx-hospital-ehr/",
            "hospital_workbench": "http://127.0.0.1:8765/medx-hospital-workbench/",
        },
        "routes": routes,
        "passed": passed,
        "failed": len(routes) - passed,
        "ok": passed == len(routes),
    }