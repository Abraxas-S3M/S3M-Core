"""Parse synthetic germline fixture envelopes into durable genomic evidence records."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from src.medical.genomic.models import (
    FIXTURE_FORMAT_VERSION,
    GermlineReportPayload,
    LabInterpretationFields,
    ReportedVariantIdentity,
    StatementCitation,
    UNREPORTED_FIELD,
    VariantReferenceContext,
)

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_FIXTURE_DIR = _REPO / "fixtures" / "medical" / "genomic"


def _optional_text(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.lower() in ("unreported", "unknown"):
        return None
    return text


def parse_fixture_document(doc: Dict[str, Any]) -> GermlineReportPayload:
    fmt = str(doc.get("fixture_format") or "").strip()
    if fmt != FIXTURE_FORMAT_VERSION:
        raise ValueError(f"unsupported fixture_format: {fmt!r}")

    variant_raw = doc.get("variant") or {}
    ref = VariantReferenceContext(
        reference_assembly=_optional_text(variant_raw.get("reference_assembly")),
        transcript_id=_optional_text(variant_raw.get("transcript_id")),
    )
    variant = ReportedVariantIdentity(
        namespace=str(variant_raw.get("namespace") or doc.get("source_namespace") or "").strip(),
        reported_variant_id=str(variant_raw.get("reported_variant_id") or "").strip(),
        reference=ref,
    )
    lab_raw = doc.get("lab_interpretation") or {}
    cites = tuple(
        StatementCitation.from_dict(c) for c in (lab_raw.get("citations") or [])
    )
    interpretation = LabInterpretationFields(
        classification=str(lab_raw.get("classification") or UNREPORTED_FIELD),
        summary=str(lab_raw.get("summary") or ""),
        citations=cites,
    )
    limitations = str(doc.get("limitations") or UNREPORTED_FIELD)
    fhir_binding = doc.get("fhir_binding")
    if fhir_binding is not None and not isinstance(fhir_binding, dict):
        raise ValueError("fhir_binding must be an object")

    return GermlineReportPayload(
        patient_id=str(doc["patient_id"]).strip(),
        source_id=str(doc["source_id"]).strip(),
        source_namespace=str(doc.get("source_namespace") or doc["source_id"]).strip(),
        report_id=str(doc["report_id"]).strip(),
        upstream_version=str(doc["upstream_version"]).strip(),
        learned_at=str(doc["learned_at"]).strip(),
        original_report_text=str(doc["original_report_text"]),
        variant=variant,
        lab_interpretation=interpretation,
        limitations=limitations,
        amended=bool(doc.get("amended")),
        predecessor_upstream_version=_optional_text(doc.get("predecessor_upstream_version")),
        delivery_id=str(doc.get("delivery_id") or doc.get("report_id")).strip(),
        fhir_binding=fhir_binding,
    )


def load_fixture_file(path: Union[str, Path]) -> GermlineReportPayload:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("fixture root must be object")
    return parse_fixture_document(data)


def load_fixture_catalog(directory: Optional[Path] = None) -> List[GermlineReportPayload]:
    root = directory or _DEFAULT_FIXTURE_DIR
    if not root.is_dir():
        return []
    docs: List[GermlineReportPayload] = []
    for path in sorted(root.glob("*.json")):
        docs.append(load_fixture_file(path))
    return docs