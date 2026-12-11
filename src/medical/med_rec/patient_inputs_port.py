"""MX-09 seam — patient-reported supplements without importing patient_inputs HTTP layer."""

from __future__ import annotations

from typing import Dict, List, Optional, Protocol

from src.medical.med_rec.constants import SOURCE_PATIENT_SUPPLEMENT
from src.medical.patient_inputs.store import PatientInputsStore


class PatientSupplementPort(Protocol):
    def list_supplement_lines(self, *, tenant_id: str, patient_id: str) -> List[Dict[str, object]]:
        ...


class DefaultPatientSupplementPort:
    def __init__(self, store: Optional[PatientInputsStore] = None) -> None:
        self._store = store

    def _resolve_store(self) -> PatientInputsStore:
        if self._store is not None:
            return self._store
        import os

        path = (os.environ.get("S3M_MEDX_PATIENT_INPUTS_DB") or "").strip() or "data/medical/patient_inputs/patient_inputs.sqlite3"
        return PatientInputsStore(path)

    def list_supplement_lines(self, *, tenant_id: str, patient_id: str) -> List[Dict[str, object]]:
        store = self._resolve_store()
        records = store.list_for_patient(tenant_id=tenant_id, patient_id=patient_id)
        out: List[Dict[str, object]] = []
        for rec in records:
            if rec.input_type != "supplement":
                continue
            body = dict(rec.body or {})
            out.append(
                {
                    "source": SOURCE_PATIENT_SUPPLEMENT,
                    "entry_id": rec.entry_id,
                    "patient_id": patient_id,
                    "body": body,
                    "verified": bool(rec.provenance.verified),
                    "created_at": rec.created_at,
                }
            )
        return out


_port: Optional[PatientSupplementPort] = None


def get_patient_supplement_port() -> PatientSupplementPort:
    global _port
    if _port is None:
        _port = DefaultPatientSupplementPort()
    return _port


def set_patient_supplement_port_for_tests(port: PatientSupplementPort) -> None:
    global _port
    _port = port


def reset_patient_supplement_port_cache() -> None:
    global _port
    _port = None
