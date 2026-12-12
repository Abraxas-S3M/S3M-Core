"""MX-44 — FHIR meta.security labels and Part 2 redisclosure notice."""

from __future__ import annotations

from src.medical.access_lifecycle.consent_models import ConsentDataCategory
from src.medical.lifecycle.export_labels import (
    PART2_REDISCLOSURE_NOTICE,
    apply_export_labels,
    build_fhir_meta_security,
    labels_from_categories,
)


def test_part2_label_and_notice() -> None:
    ctx = labels_from_categories([ConsentDataCategory.SUD_PART2.value])
    security = build_fhir_meta_security(ctx)
    codes = {item["code"] for item in security}
    assert "42CFRPart2" in codes
    resource = apply_export_labels({"resourceType": "Observation"}, ctx)
    tag_codes = {t.get("code") for t in resource["meta"].get("tag", [])}
    assert "part2-redisclosure" in tag_codes
    assert "42 CFR Part 2" in PART2_REDISCLOSURE_NOTICE


def test_restricted_confidentiality_code() -> None:
    ctx = labels_from_categories(["restricted", "mental_health"])
    security = build_fhir_meta_security(ctx)
    conf = next(s for s in security if "Confidentiality" in s["system"])
    assert conf["code"] == "R"
