"""Merged per-domain MEDX translation catalogs (MX-03)."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Tuple

_I18N_DIR = Path(__file__).resolve().parents[2] / "configs" / "medical" / "i18n"
_SUPPORTED_LOCALES = ("en", "ar")


class I18nCatalogError(Exception):
    """Invalid or inconsistent translation catalogs."""


@lru_cache(maxsize=1)
def _load_catalogs() -> Tuple[Dict[str, Dict[str, str]], Dict[str, set[str]]]:
    if not _I18N_DIR.is_dir():
        raise I18nCatalogError(f"missing i18n directory: {_I18N_DIR}")

    by_locale: Dict[str, Dict[str, str]] = {loc: {} for loc in _SUPPORTED_LOCALES}
    domains_by_locale: Dict[str, set[str]] = {loc: set() for loc in _SUPPORTED_LOCALES}

    for path in sorted(_I18N_DIR.glob("*.*.json")):
        stem = path.stem
        if "." not in stem:
            continue
        domain, locale = stem.rsplit(".", 1)
        if locale not in _SUPPORTED_LOCALES:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise I18nCatalogError(f"catalog must be a JSON object: {path}")
        for key, value in data.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise I18nCatalogError(f"non-string entry in {path}: {key!r}")
            fq = f"{domain}.{key}"
            if fq in by_locale[locale]:
                raise I18nCatalogError(f"duplicate translation key {fq} for locale {locale}")
            by_locale[locale][fq] = value
        domains_by_locale[locale].add(domain)

    return by_locale, domains_by_locale


def missing_translation_keys(locale: str = "ar") -> Dict[str, str]:
    """English keys without a counterpart in `locale` (for CI parity checks)."""
    catalogs, _ = _load_catalogs()
    en = catalogs.get("en", {})
    other = catalogs.get(locale, {})
    return {key: en[key] for key in sorted(en.keys()) if key not in other}


def translate(key: str, locale: str = "en", **kwargs: Any) -> str:
    catalogs, _ = _load_catalogs()
    lang = (locale or "en").strip().lower()
    if lang not in catalogs:
        lang = "en"
    template = catalogs[lang].get(key) or catalogs["en"].get(key)
    if template is None:
        raise KeyError(f"missing translation: {key}")
    if kwargs:
        try:
            return template.format(**kwargs)
        except KeyError:
            return template
    return template


def clear_i18n_cache() -> None:
    _load_catalogs.cache_clear()
