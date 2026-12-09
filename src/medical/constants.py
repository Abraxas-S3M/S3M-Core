"""MEDX vault prefix constants — mirrors configs/medical/medx_storage.yaml."""

from __future__ import annotations

MEDX_STAGE_PREFIX = "medx/"
PREFIX_MANIFESTS = "medx/00-manifests/"
PREFIX_QUARANTINE = "medx/01-quarantine-original/"
PREFIX_AUDITED = "medx/02-security-audited/"
PREFIX_QUANTIZED = "medx/03-quantized/"
PREFIX_DEPLOYMENT = "medx/04-deployment-ready/"
PREFIX_SOURCES = "medx/sources/"

ALL_PIPELINE_PREFIXES = (
    PREFIX_MANIFESTS,
    PREFIX_QUARANTINE,
    PREFIX_AUDITED,
    PREFIX_QUANTIZED,
    PREFIX_DEPLOYMENT,
)