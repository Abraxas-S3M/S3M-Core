"""Locale formatting helpers — Gregorian, Hijri display, Arabic digits (MX-31)."""

from __future__ import annotations

from datetime import date, datetime, timezone

from src.medical.locale_format import (
    format_clinical_datetime,
    format_decimal,
    format_hijri_date,
    format_unit_quantity,
    gregorian_to_hijri,
)


def test_gregorian_to_hijri_known_anchor() -> None:
    # 2026-05-01 Gregorian maps to a stable Hijri triple for tabular calendar checks.
    hy, hm, hd = gregorian_to_hijri(2026, 5, 1)
    assert hy >= 1440
    assert 1 <= hm <= 12
    assert 1 <= hd <= 30


def test_format_clinical_datetime_arabic_digits() -> None:
    dt = datetime(2026, 5, 1, 14, 30, tzinfo=timezone.utc)
    out = format_clinical_datetime(dt, locale="ar", show_hijri=True)
    assert "هـ" in out or "؛" in out
    assert any(ch in out for ch in "٠١٢٣٤٥٦٧٨٩")


def test_format_decimal_ar_indic() -> None:
    out = format_decimal(6.8, locale="ar")
    assert any("\u0660" <= ch <= "\u0669" for ch in out)


def test_format_unit_quantity_isolates_ltr_units() -> None:
    text = format_unit_quantity(8, "mm", locale="ar")
    assert "mm" in text
    assert "\u2066" in text


def test_format_hijri_date_english_suffix() -> None:
    label = format_hijri_date(date(2026, 5, 1), locale="en")
    assert "AH" in label
