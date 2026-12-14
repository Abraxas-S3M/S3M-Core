"""Synthetic clinician patient search — tenant scoped (MX-55)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from src.medical.scheduling.worklist_seed import _PATIENTS, _TENANT
from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass(frozen=True)
class PatientSearchRow:
    patient_id: str
    display_name: str
    age: int
    sex: str
    mrn: str
    tenant_id: str


def _catalog() -> List[PatientSearchRow]:
    rows: List[PatientSearchRow] = []
    for pid, name, age, sex, mrn, *_rest in _PATIENTS:
        rows.append(
            PatientSearchRow(
                patient_id=pid,
                display_name=name,
                age=int(age),
                sex=str(sex),
                mrn=str(mrn),
                tenant_id=_TENANT,
            )
        )
    return rows


def search_patients(
    *,
    principal: MedxWorkflowPrincipal,
    query: str,
    limit: int = 20,
) -> List[dict]:
    q = (query or "").strip().lower()
    if not q:
        return []
    page = min(max(1, limit), 50)
    items: List[dict] = []
    for row in _catalog():
        if row.tenant_id != principal.tenant_id:
            continue
        if not principal.allows_patient(row.patient_id):
            continue
        haystack = f"{row.display_name} {row.mrn} {row.patient_id}".lower()
        if q not in haystack and q.replace("mrn", "").strip() not in haystack:
            # Allow partial MRN digits
            digits = "".join(ch for ch in q if ch.isdigit())
            mrn_digits = "".join(ch for ch in row.mrn if ch.isdigit())
            if not digits or digits not in mrn_digits:
                continue
        items.append(
            {
                "patient_id": row.patient_id,
                "display_name": row.display_name,
                "age": row.age,
                "sex": row.sex,
                "mrn": row.mrn,
            }
        )
        if len(items) >= page:
            break
    return items
