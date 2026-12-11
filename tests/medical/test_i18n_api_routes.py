"""Unified i18n catalog HTTP surface (MX-31)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.medical.i18n import clear_i18n_cache
from src.medical.workflow.demo_app import create_medx_demo_app


@pytest.fixture()
def medx_demo_client() -> TestClient:
    return TestClient(create_medx_demo_app())


def test_catalog_endpoint_returns_workflow_strings(medx_demo_client: TestClient) -> None:
    clear_i18n_cache()
    resp = medx_demo_client.get("/api/medical/i18n/catalog/workflow", params={"locale": "ar"})
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("demo.title")


def test_locale_meta_rtl_for_arabic(medx_demo_client: TestClient) -> None:
    resp = medx_demo_client.get("/api/medical/i18n/locale/meta", params={"locale": "ar"})
    assert resp.status_code == 200
    assert resp.json()["layout_direction"] == "rtl"


def test_glossary_catalog_parity_keys() -> None:
    from pathlib import Path
    import json

    root = Path(__file__).resolve().parents[2] / "configs" / "medical" / "i18n"
    en = json.loads((root / "glossary.en.json").read_text(encoding="utf-8"))
    ar = json.loads((root / "glossary.ar.json").read_text(encoding="utf-8"))
    assert set(en.keys()) == set(ar.keys())
    assert en["reviewer_signoff"].startswith("DRAFT")
