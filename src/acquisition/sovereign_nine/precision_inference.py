"""Infer checkpoint numeric precision from publisher config sidecars."""

from __future__ import annotations

import json
from typing import Any, Mapping, Optional


def infer_native_precision_from_config(config_doc: Mapping[str, Any]) -> Optional[str]:
    """Return catalog-style precision label from config.json (and embedded quantization metadata)."""
    dtype = str(config_doc.get("dtype") or "").strip().lower()
    quant = config_doc.get("quantization_config")
    quant_method = ""
    if isinstance(quant, dict):
        quant_method = str(quant.get("quant_method") or "").strip().lower()

    if quant_method == "fp8":
        if "bf16" in dtype or "bfloat16" in dtype:
            return "fp8_bf16_mixed"
        return "fp8"
    if quant_method in {"mxfp4", "nvfp4"}:
        return quant_method
    if dtype in {"bfloat16", "bf16"}:
        return "bf16"
    if dtype in {"float16", "fp16"}:
        return "fp16"
    return None


def load_config_precision_from_path(local_config_path: str) -> Optional[str]:
    try:
        doc = json.loads(open(local_config_path, encoding="utf-8").read())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    return infer_native_precision_from_config(doc)