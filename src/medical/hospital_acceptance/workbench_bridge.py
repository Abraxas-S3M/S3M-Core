"""Record HTTP routes verified for hospital workbench ↔ demo06 correlation."""

from __future__ import annotations

from typing import Any, Dict, List


def workbench_route_inventory() -> List[Dict[str, str]]:
    return [
        {"method": "GET", "route": "/api/medx/workflow/hospital-launch/demo/workbench/home", "integration": "integrated"},
        {"method": "GET", "route": "/api/medx/workflow/hospital-launch/demo/workbench/timeline", "integration": "integrated"},
        {"method": "GET", "route": "/api/medx/workflow/hospital-launch/demo/workbench/follow-up", "integration": "integrated"},
        {
            "method": "GET",
            "route": "/api/medx/workflow/hospital-launch/demo/workbench/follow-up/obligations/{obligation_id}",
            "integration": "integrated",
        },
        {"method": "GET", "route": "/api/medx/workflow/hospital-launch/demo/workbench/amended-report", "integration": "integrated"},
        {"method": "GET", "route": "/api/medx/workflow/hospital-launch/demo/workbench/case-correlation", "integration": "integrated"},
        {"method": "GET", "route": "/api/medx/workflow/hospital-launch/demo/workbench/patient-responses", "integration": "integrated"},
        {"method": "GET", "route": "/medx-hospital-workbench/", "integration": "fixture_ui"},
        {"method": "GET", "route": "/medx-hospital-ehr/", "integration": "fixture_ui"},
        {"method": "GET", "route": "/medx-demo/", "integration": "fixture_only_standalone"},
        {
            "method": "POST",
            "route": "/api/medx/workflow/synthetic-case/demo06/*",
            "integration": "authoritative_writes",
        },
    ]


def remaining_dependencies() -> List[Dict[str, str]]:
    return [
        {
            "capability": "Pilot patient companion thread (/api/medx/workflow/pilot/*)",
            "status": "fixture_only",
            "reason": "Separate PilotStoreLayout; not merged into hospital session",
        },
        {
            "capability": "Live SMART OAuth + hospital IdP federation",
            "status": "missing",
            "reason": "Local simulated IdP only",
        },
    ]


def bridge_summary_placeholder() -> Dict[str, Any]:
    return {
        "note": "Full HTTP matrix exercised by tests/medical/test_hospital_acceptance_workbench_bridge.py",
        "routes": workbench_route_inventory(),
        "remaining_dependencies": remaining_dependencies(),
    }