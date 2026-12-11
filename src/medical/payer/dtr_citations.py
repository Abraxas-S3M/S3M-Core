"""Citation validation for DTR answers sourced from the Patient Evidence Twin."""

from __future__ import annotations

import re
from typing import Set

_PET_REF_RE = re.compile(r"\bPET:[A-Za-z0-9:_-]+\b")


def extract_pet_refs(text: str) -> Set[str]:
    return set(_PET_REF_RE.findall(text or ""))


def dtr_citations_subset_valid(text: str, allowed_refs: Set[str]) -> bool:
    cited = extract_pet_refs(text)
    if not cited:
        return False
    return cited.issubset(allowed_refs)
