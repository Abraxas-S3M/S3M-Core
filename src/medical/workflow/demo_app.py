"""Isolated FastAPI factory for synthetic MEDX workflow demo (no quad-engine subsystems)."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from src.api.medical_crypto_routes import router as medical_crypto_router
from src.api.medical_cds_hooks_routes import router as cds_hooks_router
from src.api.medical_hospital_launch_routes import hospital_launch_router
from src.api.medical_smart_interop_routes import router as smart_interop_router
from src.api.medical_model_gateway_routes import model_gateway_router
from src.api.medical_i18n_routes import router as medical_i18n_router
from src.api.medical_precision_routes import router as precision_router
from src.api.medical_routes import medical_router
from src.api.medical_workflow_demo_routes import demo_router
from src.medical.workflow import dependencies as medx_workflow_dependencies


def create_medx_demo_app() -> FastAPI:
    """MEDX-only app: enables workflow flag by default and mounts the synthetic web surface."""
    os.environ.setdefault("S3M_MEDX_API_ENABLED", "true")
    os.environ.setdefault("S3M_MEDX_WORKFLOW_ENABLED", "true")
    os.environ.setdefault("S3M_MEDX_INFERENCE_ENABLED", "false")
    os.environ.setdefault("S3M_MEDX_FIXTURE_AUTH", "1")

    app = FastAPI(
        title="S3M MEDX Synthetic Workflow Demo",
        description="SYNTHETIC healthcare workflow rehearsal — not for clinical use.",
        version="0.1.0-demo",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(medical_router, tags=["MEDX Healthcare"])
    app.include_router(medical_i18n_router, tags=["MEDX i18n"])
    app.include_router(medical_crypto_router, tags=["MEDX Crypto Agility"])
    app.include_router(model_gateway_router, tags=["MEDX Model Gateway"])
    app.include_router(precision_router)
    app.include_router(demo_router, prefix="/api/medx/workflow", tags=["MEDX Workflow Demo"])
    app.include_router(hospital_launch_router, prefix="/api/medx/workflow")
    app.include_router(smart_interop_router)
    app.include_router(cds_hooks_router)
    app.dependency_overrides[medx_workflow_dependencies.get_medx_workflow_principal] = (
        medx_workflow_dependencies.get_medx_workflow_principal_or_fixture
    )

    static_dir = Path(__file__).resolve().parent / "static"
    shared_static = static_dir / "shared"
    operator_static = static_dir / "operator"
    hospital_static = static_dir / "hospital"
    patient_static = static_dir / "patient"
    if shared_static.is_dir():
        app.mount("/medx-ui", StaticFiles(directory=str(shared_static), html=False), name="medx-ui")
    if static_dir.is_dir():
        app.mount("/medx-demo", StaticFiles(directory=str(static_dir), html=True), name="medx-demo")
    if patient_static.is_dir():
        app.mount(
            "/medx-patient-demo",
            StaticFiles(directory=str(patient_static), html=True),
            name="medx-patient-demo",
        )
    if hospital_static.is_dir():
        ehr_dir = hospital_static / "ehr"
        wb_dir = hospital_static / "workbench"
        if ehr_dir.is_dir():
            app.mount("/medx-hospital-ehr", StaticFiles(directory=str(ehr_dir), html=True), name="medx-hospital-ehr")
        if wb_dir.is_dir():
            app.mount(
                "/medx-hospital-workbench",
                StaticFiles(directory=str(wb_dir), html=True),
                name="medx-hospital-workbench",
            )
    if operator_static.is_dir():
        app.mount(
            "/medx-operator-demo",
            StaticFiles(directory=str(operator_static), html=True),
            name="medx-operator-demo",
        )

    @app.get("/")
    async def _root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/medx-demo/")

    return app
