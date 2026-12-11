"""Exposure events, ILER-style provenance, and Signature contributions (MX-27)."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

import yaml

from src.medical.military.models import (
    DRAFT_NOTICE,
    ExposureEvent,
    ExposureSignatureContribution,
    SurveillanceProtocolRef,
)

_LOG = logging.getLogger("medx.military.exposure")
_PROTOCOLS_PATH = Path("configs/medical/military_exposure_protocols.yaml")
_ALLOWED_SOURCES = frozenset(
    {
        "iler_export",
        "occupational_log",
        "clinician_entry",
        "synthetic_fixture",
    }
)


def _load_protocol_catalog(path: Path | None = None) -> List[Dict[str, Any]]:
    catalog_path = path or _PROTOCOLS_PATH
    if not catalog_path.is_file():
        _LOG.warning("military exposure protocol catalog missing: %s", catalog_path)
        return []
    try:
        raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        _LOG.warning("failed to load exposure protocols: %s", exc)
        return []
    protocols = raw.get("protocols")
    if not isinstance(protocols, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in protocols:
        if isinstance(item, dict) and item.get("id"):
            out.append(item)
    return out


def validate_exposure_source(source: str) -> str:
    token = (source or "").strip().lower()
    if token not in _ALLOWED_SOURCES:
        raise ValueError(f"unsupported_exposure_source:{token or 'empty'}")
    return token


def exposure_fingerprint(event: ExposureEvent) -> str:
    """Stable hash for Signature linkage without leaking raw location in commander views."""
    material = "|".join(
        [
            event.agent_class.strip().lower(),
            event.period_start.strip(),
            event.period_end.strip(),
            event.source.strip().lower(),
            f"{event.confidence:.3f}",
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def map_exposures_to_protocols(
    events: Sequence[ExposureEvent],
    *,
    catalog: Sequence[Mapping[str, Any]] | None = None,
) -> List[SurveillanceProtocolRef]:
    """Match agent classes to clinician-curated YAML protocols (configurable, not executed)."""
    rows = list(catalog) if catalog is not None else _load_protocol_catalog()
    if not rows or not events:
        return []
    classes: set[str] = {e.agent_class.strip().lower() for e in events}
    seen: set[str] = set()
    mapped: List[SurveillanceProtocolRef] = []
    for proto in rows:
        pid = str(proto.get("id") or "").strip()
        if not pid or pid in seen:
            continue
        agent_classes = proto.get("agent_classes") or []
        if not isinstance(agent_classes, list):
            continue
        normalized = {str(a).strip().lower() for a in agent_classes}
        if not classes.intersection(normalized):
            continue
        seen.add(pid)
        mapped.append(
            SurveillanceProtocolRef(
                protocol_id=pid,
                title=str(proto.get("title") or pid),
                screening_interval_months=int(proto.get("screening_interval_months") or 12),
            )
        )
    return mapped


def build_signature_contribution(
    patient_ref: str,
    events: Sequence[ExposureEvent],
) -> ExposureSignatureContribution:
    for event in events:
        validate_exposure_source(event.source)
    fingerprints = sorted({exposure_fingerprint(e) for e in events})
    protocols = map_exposures_to_protocols(events)
    return ExposureSignatureContribution(
        patient_ref=patient_ref,
        exposure_fingerprints=fingerprints,
        recommended_protocols=protocols,
        draft_notice=DRAFT_NOTICE,
    )
