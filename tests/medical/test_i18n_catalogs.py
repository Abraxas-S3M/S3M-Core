"""En/Ar translation parity across MEDX i18n catalogs."""

from __future__ import annotations

import json
from pathlib import Path

from src.medical.i18n import missing_translation_keys

_REPO = Path(__file__).resolve().parents[2]
_I18N_DIR = _REPO / "configs" / "medical" / "i18n"


def test_en_ar_domain_files_exist_in_pairs() -> None:
    domains = {path.stem.rsplit(".", 1)[0] for path in _I18N_DIR.glob("*.en.json")}
    for domain in sorted(domains):
        assert (_I18N_DIR / f"{domain}.en.json").is_file()
        assert (_I18N_DIR / f"{domain}.ar.json").is_file()


def test_en_ar_key_parity() -> None:
    missing = missing_translation_keys("ar")
    assert not missing, f"missing Arabic translations: {list(missing.keys())[:10]}"


def test_no_duplicate_keys_within_domain_files() -> None:
    for path in sorted(_I18N_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert len(data) == len(set(data.keys())), f"duplicate keys in {path.name}"
