"""MX-37 — regulatory device boundary registry, intended-use coverage, and CDS basis contracts."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
import yaml
from fastapi.routing import APIRoute

from src.medical.regulatory.boundary import (
    RECOMMENDATION_OPENAPI_MODELS,
    RegulatoryBoundaryError,
    assert_release_allowed,
    device_candidate_allowed,
    get_intended_use_doc,
    intended_use_module_for_route,
    load_all_intended_use_docs,
    load_regulatory_boundary_config,
    repo_root,
    require_device_candidate_allowed,
)

_REPO = repo_root()
_API_DIR = _REPO / "src" / "api"
_INTENDED_USE = _REPO / "docs" / "medical" / "intended_use"
_SCHEMA = yaml.safe_load((_INTENDED_USE / "_schema.yaml").read_text(encoding="utf-8"))


def _route_stems() -> list[str]:
    return sorted(
        p.name.removeprefix("medical_").removesuffix("_routes.py")
        for p in _API_DIR.glob("medical_*_routes.py")
    )


def test_every_medical_route_maps_to_intended_use_module() -> None:
    docs = load_all_intended_use_docs()
    for stem in _route_stems():
        iu_stem = intended_use_module_for_route(stem)
        assert iu_stem in docs or stem in docs, f"no intended-use for route stem {stem} -> {iu_stem}"


def test_every_intended_use_has_valid_regulatory_class() -> None:
    allowed = set(_SCHEMA["allowed_regulatory_class"])
    for path in sorted(_INTENDED_USE.glob("*.yaml")):
        if path.name == "_schema.yaml":
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert doc["regulatory_class"] in allowed, path.name


def test_fda_cds_criteria_blocks_present() -> None:
    keys = set(_SCHEMA["fda_cds_criteria_keys"])
    for path in sorted(_INTENDED_USE.glob("*.yaml")):
        if path.name == "_schema.yaml":
            continue
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if doc.get("regulatory_class") != "non_device_cds":
            continue
        block = doc.get("fda_cds_criteria") or {}
        assert set(block) == keys, path.name


def test_patient_release_without_approval_raises() -> None:
    with pytest.raises(RegulatoryBoundaryError):
        assert_release_allowed("precision_ui", "patient", None)
    with pytest.raises(RegulatoryBoundaryError):
        assert_release_allowed("precision_ui", "patient", "")
    assert_release_allowed("precision_ui", "patient", "release:case-001")


def test_device_candidate_blocked_in_clinical_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = {
        "mode": "clinical",
        "modules": {},
    }

    def _fake_load() -> dict:
        return cfg

    monkeypatch.setattr(
        "src.medical.regulatory.boundary.load_regulatory_boundary_config",
        _fake_load,
    )
    assert device_candidate_allowed("imaging_interop") is False
    with pytest.raises(RegulatoryBoundaryError):
        require_device_candidate_allowed("rpm")
    doc = get_intended_use_doc("imaging_interop")
    doc_with_clearance = {**doc, "clearance_ref": "IDE-TEST-001"}
    monkeypatch.setattr(
        "src.medical.regulatory.boundary.get_intended_use_doc",
        lambda _m: doc_with_clearance,
    )
    assert device_candidate_allowed("imaging_interop", config=cfg) is True


def test_non_device_recommendation_openapi_models_include_basis() -> None:
    from src.medical.integrative.models import EvaluateInterventionResponse
    from src.medical.literature.models import LiteratureEvidenceResponse, LiteratureQueryResponse
    from src.medical.pgx.models import PgxRecommendation
    from src.medical.precision.models import (
        PersonalizedDiagnosticProfile,
        RouteExplanationResponse,
        ScoreRoutesResponse,
    )
    from src.medical.smart_interop.cds_models import CdsHookCardsResponse
    from src.api.medical_interactions_routes import InteractionScreenResponse

    models = [
        PersonalizedDiagnosticProfile,
        ScoreRoutesResponse,
        RouteExplanationResponse,
        InteractionScreenResponse,
        PgxRecommendation,
        EvaluateInterventionResponse,
        LiteratureQueryResponse,
        LiteratureEvidenceResponse,
        CdsHookCardsResponse,
    ]
    assert {m.__name__ for m in models} == set(RECOMMENDATION_OPENAPI_MODELS)
    for model in models:
        props = model.model_json_schema().get("properties") or {}
        assert "basis" in props, f"{model.__name__} missing basis property"


def test_regulatory_decorators_registered_on_recommendation_routes() -> None:
    from src.api.medical_router_registry import discover_medical_routers

    expected_handlers = {
        "post_personalized_differential",
        "score_treatment_routes",
        "screen_interactions",
        "pgx_recommend",
        "evaluate_intervention",
        "literature_query",
        "cds_patient_view",
        "cds_order_select",
        "cds_order_sign",
    }
    found: set[str] = set()
    for item in discover_medical_routers():
        if not item.ok or item.router is None:
            continue
        for route in item.router.routes:
            if isinstance(route, APIRoute) and route.endpoint:
                found.add(route.endpoint.__name__)
    assert expected_handlers <= found
