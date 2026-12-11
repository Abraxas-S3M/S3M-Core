"""PGx phenotype port — MX-17 will own production calling; synthetic map until then."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path
from typing import Dict, Mapping

_REPO = Path(__file__).resolve().parents[3]
_PHENOTYPE_FIXTURE = _REPO / "fixtures" / "medical" / "smart" / "synthetic_pgx_phenotypes_v1.json"


class PgxPhenotypeProvider(ABC):
    """Read-only PGx phenotypes for CDS medication hooks (no variant calling here)."""

    @abstractmethod
    def phenotypes_for_patient(self, patient_fhir_id: str) -> Mapping[str, str]:
        raise NotImplementedError


class SyntheticPgxPhenotypeProvider(PgxPhenotypeProvider):
    """Engineering fixture map — replace with src.medical.pgx when MX-17 merges."""

    def __init__(self, fixture_path: Path | None = None) -> None:
        path = fixture_path or _PHENOTYPE_FIXTURE
        data = json.loads(path.read_text(encoding="utf-8"))
        raw = data.get("patient_phenotype_map") or {}
        self._map: Dict[str, Dict[str, str]] = {
            str(k): {str(g): str(p) for g, p in (v or {}).items()} for k, v in raw.items()
        }

    def phenotypes_for_patient(self, patient_fhir_id: str) -> Mapping[str, str]:
        key = (patient_fhir_id or "").strip()
        if key in self._map:
            return dict(self._map[key])
        bare = key.split("/")[-1] if "/" in key else key
        if bare in self._map:
            return dict(self._map[bare])
        return {}


@lru_cache(maxsize=1)
def get_pgx_phenotype_provider() -> PgxPhenotypeProvider:
    return SyntheticPgxPhenotypeProvider()
