"""Unified MEDX translation catalog API for static/demo shells (MX-31)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from src.medical.locale_format import (
    format_clinical_datetime,
    format_decimal,
    format_unit_quantity,
    gregorian_to_hijri,
)
from src.medical.patient_companion.locale import is_rtl, normalize_language

router = APIRouter(prefix="/api/medical/i18n", tags=["MEDX i18n"])

_I18N_ROOT = Path(__file__).resolve().parents[2] / "configs" / "medical" / "i18n"
_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SUPPORTED = frozenset({"en", "ar"})


def _load_domain_catalog(domain: str, locale: str) -> Dict[str, str]:
    if not _DOMAIN_RE.fullmatch(domain):
        raise HTTPException(status_code=400, detail="invalid domain name")
    loc = normalize_language(locale)
    if loc not in _SUPPORTED:
        loc = "en"
    path = _I18N_ROOT / f"{domain}.{loc}.json"
    if not path.is_file():
        path = _I18N_ROOT / f"{domain}.en.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"unknown i18n domain: {domain}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise HTTPException(status_code=500, detail="corrupt catalog")
    out: Dict[str, str] = {}
    for key, value in data.items():
        if isinstance(key, str) and isinstance(value, str):
            out[key] = value
    return out


@router.get("/catalog/{domain}")
async def get_catalog(domain: str, locale: str = Query("en", max_length=16)) -> Dict[str, str]:
    """Return flat string map for a MEDX i18n domain (static pages fetch this)."""
    return _load_domain_catalog(domain, locale)


@router.get("/locale/meta")
async def locale_meta(locale: str = Query("en", max_length=16)) -> Dict[str, str]:
    lang = normalize_language(locale)
    return {
        "locale": lang,
        "layout_direction": "rtl" if is_rtl(lang) else "ltr",
        "gregorian_label": "ميلادي" if lang == "ar" else "Gregorian",
        "hijri_label": "هجري" if lang == "ar" else "Hijri",
    }


@router.get("/format/datetime")
async def format_datetime_api(
    iso: str = Query(..., min_length=8, max_length=64),
    locale: str = Query("en", max_length=16),
    show_hijri: bool = Query(False),
) -> Dict[str, str]:
    """Server-side formatting mirror for unit tests and thin clients."""
    lang = normalize_language(locale)
    return {
        "formatted": format_clinical_datetime(iso, locale=lang, show_hijri=show_hijri),
        "locale": lang,
    }


@router.get("/format/number")
async def format_number_api(
    value: str = Query(..., max_length=32),
    locale: str = Query("en", max_length=16),
) -> Dict[str, str]:
    lang = normalize_language(locale)
    return {"formatted": format_decimal(value, locale=lang), "locale": lang}


@router.get("/format/quantity")
async def format_quantity_api(
    value: str = Query(..., max_length=32),
    unit: str = Query(..., max_length=32),
    locale: str = Query("en", max_length=16),
) -> Dict[str, str]:
    lang = normalize_language(locale)
    return {
        "formatted": format_unit_quantity(value, unit, locale=lang),
        "locale": lang,
    }


@router.get("/convert/hijri")
async def hijri_convert(
    year: int = Query(..., ge=1582, le=2100),
    month: int = Query(..., ge=1, le=12),
    day: int = Query(..., ge=1, le=31),
) -> Dict[str, int]:
    hy, hm, hd = gregorian_to_hijri(year, month, day)
    return {"hijri_year": hy, "hijri_month": hm, "hijri_day": hd}


@router.get("/client/medx_locale.js")
async def medx_locale_client() -> FileResponse:
    """Shared browser locale helper (offline-friendly; same file as workflow/static/shared)."""
    path = (
        Path(__file__).resolve().parents[1]
        / "medical"
        / "workflow"
        / "static"
        / "shared"
        / "medx_locale.js"
    )
    if not path.is_file():
        raise HTTPException(status_code=404, detail="locale client missing")
    return FileResponse(path, media_type="application/javascript")
