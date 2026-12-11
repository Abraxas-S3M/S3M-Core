"""Locale-aware clinical display formatting — Gregorian dates, optional Hijri, numbers, SI units (MX-31).

Hijri conversion uses the tabular Islamic calendar (30-year cycle) for patient-facing display only;
it is not used for scheduling, billing, or medico-legal timestamps (those stay UTC/Gregorian).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional, Union

from src.medical.patient_companion.locale import normalize_language

_GREG_MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

_HIJRI_MONTHS_EN = (
    "Muharram",
    "Safar",
    "Rabi I",
    "Rabi II",
    "Jumada I",
    "Jumada II",
    "Rajab",
    "Sha'ban",
    "Ramadan",
    "Shawwal",
    "Dhu al-Qi'dah",
    "Dhu al-Hijjah",
)

_HIJRI_MONTHS_AR = (
    "محرم",
    "صفر",
    "ربيع الأول",
    "ربيع الآخر",
    "جمادى الأولى",
    "جمادى الآخرة",
    "رجب",
    "شعبان",
    "رمضان",
    "شوال",
    "ذو القعدة",
    "ذو الحجة",
)

_WESTERN_ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥ٶ٧٨٩")


def gregorian_to_hijri(year: int, month: int, day: int) -> tuple[int, int, int]:
    """Tabular Islamic calendar (civil) approximation — display-only."""
    if month < 3:
        year -= 1
        month += 12
    jd = day + int((153 * month - 457) / 5) + 365 * year + year // 4 - year // 100 + year // 400 + 1721119
    lunar = jd - 1948440 + 10632
    n = int((lunar - 1) / 10631)
    lunar = lunar - 10631 * n + 354
    j = (int((10985 - lunar) / 5316)) * (int((50 * lunar) / 17719)) + (int(lunar / 5670)) * (
        int((43 * lunar) / 15238)
    )
    lunar = (
        lunar
        - (int((30 - j) / 15)) * (int((17719 * j) / 50))
        - (int(j / 16)) * (int((15238 * j) / 43))
        + 29
    )
    hy = 30 * n + j - 30
    hm = int((24 * lunar) / 709)
    hd = lunar - int((709 * hm) / 24)
    return hy, hm, hd


def _western_to_arabic_digits(text: str) -> str:
    return text.translate(_WESTERN_ARABIC_DIGITS)


def format_hijri_date(d: date, *, locale: str = "en") -> str:
    """Human-readable Hijri date for companion UI (synthetic education strings)."""
    hy, hm, hd = gregorian_to_hijri(d.year, d.month, d.day)
    lang = normalize_language(locale)
    if lang == "ar":
        month_name = _HIJRI_MONTHS_AR[hm - 1]
        body = f"{hd} {month_name} {hy} هـ"
        return _western_to_arabic_digits(body)
    month_name = _HIJRI_MONTHS_EN[hm - 1]
    return f"{hd} {month_name} {hy} AH"


def format_gregorian_date(d: date, *, locale: str = "en") -> str:
    lang = normalize_language(locale)
    if lang == "ar":
        # ISO-like order with Arabic month name for screen readers in RTL shells.
        month_name = {
            1: "يناير",
            2: "فبراير",
            3: "مارس",
            4: "أبريل",
            5: "مايو",
            6: "يونيو",
            7: "يوليو",
            8: "أغسطس",
            9: "سبتمبر",
            10: "أكتوبر",
            11: "نوفمبر",
            12: "ديسمبر",
        }[d.month]
        return _western_to_arabic_digits(f"{d.day} {month_name} {d.year}")
    return f"{_GREG_MONTHS_EN[d.month - 1]} {d.day}, {d.year}"


def format_clinical_datetime(
    value: Union[datetime, date, str],
    *,
    locale: str = "en",
    show_hijri: bool = False,
) -> str:
    """Gregorian clinical timestamp with optional Hijri parenthetical."""
    if isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            d = date.fromisoformat(value[:10])
            greg = format_gregorian_date(d, locale=locale)
            if not show_hijri:
                return greg
            hijri = format_hijri_date(d, locale=locale)
            sep = "؛ " if normalize_language(locale) == "ar" else "; "
            return f"{greg}{sep}{hijri}"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        d = dt.date()
        time_part = dt.strftime("%H:%M UTC")
        if normalize_language(locale) == "ar":
            time_part = _western_to_arabic_digits(time_part.replace("UTC", "ت ع م"))
    else:
        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            d = dt.date()
            time_part = dt.astimezone(timezone.utc).strftime("%H:%M UTC")
            if normalize_language(locale) == "ar":
                time_part = _western_to_arabic_digits(time_part.replace("UTC", "ت ع م"))
        else:
            d = value
            time_part = ""
    greg = format_gregorian_date(d, locale=locale)
    if not show_hijri:
        return f"{greg} {time_part}".strip()
    hijri = format_hijri_date(d, locale=locale)
    sep = "؛ " if normalize_language(locale) == "ar" else "; "
    return f"{greg} {time_part}{sep}{hijri}".strip()


def format_decimal(
    value: Union[int, float, str],
    *,
    locale: str = "en",
    maximum_fraction_digits: int = 2,
) -> str:
    """Locale numeral shaping (Arabic-Indic digits in ar)."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    formatted = f"{num:.{maximum_fraction_digits}f}".rstrip("0").rstrip(".")
    if normalize_language(locale) == "ar":
        return _western_to_arabic_digits(formatted)
    return formatted


def format_unit_quantity(
    value: Union[int, float, str],
    unit: str,
    *,
    locale: str = "en",
) -> str:
    """Keep SI/Latin units LTR inside RTL paragraphs (matches patient companion bidi policy)."""
    from src.medical.patient_companion.locale import isolate_ltr_tokens

    qty = format_decimal(value, locale=locale)
    raw = f"{qty} {unit.strip()}"
    if normalize_language(locale) == "ar":
        return isolate_ltr_tokens(raw)
    return raw


def hijri_for_gregorian(iso_date: str) -> Optional[tuple[int, int, int]]:
    """Parse YYYY-MM-DD and return Hijri tuple, or None when invalid."""
    try:
        d = date.fromisoformat(iso_date[:10])
    except ValueError:
        return None
    return gregorian_to_hijri(d.year, d.month, d.day)
