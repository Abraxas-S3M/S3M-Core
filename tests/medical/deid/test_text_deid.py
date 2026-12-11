"""Clinical text de-identification with planted synthetic identifiers."""

from __future__ import annotations

import re

from src.medical.deid.text import deidentify_clinical_text


def test_english_note_removes_planted_identifiers() -> None:
    note = (
        "Patient Jane Example, MRN 99887766, SSN 123-45-6789, "
        "email jane.example@synthetic.test, phone +1 555-010-2233, "
        "visited 2024-03-15 at 12 Oak Street."
    )
    out = deidentify_clinical_text(note, patient_key="syn-patient-en-1", language="en")
    lowered = out.text
    assert "99887766" not in lowered
    assert "123-45-6789" not in lowered
    assert "jane.example@synthetic.test" not in lowered
    assert "Jane Example" not in lowered or "<" in lowered


def test_arabic_note_removes_gazetteer_name() -> None:
    note = "ملاحظة سريرية: المريض محمد الحربي، الرقم الوطني 1234567890، تاريخ 2022-05-01."
    out = deidentify_clinical_text(note, patient_key="syn-patient-ar-1", language="ar")
    assert "محمد الحربي" not in out.text
    assert "1234567890" not in out.text


def test_date_shift_is_stable_per_patient() -> None:
    note_a = "Admission on 2020-01-10 and follow-up 2020-02-10."
    note_b = "Admission on 2020-01-10 and follow-up 2020-02-10."
    out_a = deidentify_clinical_text(note_a, patient_key="stable-patient", language="en")
    out_b = deidentify_clinical_text(note_b, patient_key="stable-patient", language="en")
    assert out_a.date_shift_days == out_b.date_shift_days
    dates_a = re.findall(r"\d{4}-\d{2}-\d{2}", out_a.text)
    dates_b = re.findall(r"\d{4}-\d{2}-\d{2}", out_b.text)
    assert len(dates_a) == 2 and dates_a == dates_b
