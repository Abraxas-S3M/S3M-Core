from src.medical.security_events.phi_patterns import scrub_phi_surface


def test_scrub_synthetic_patient_and_mrn() -> None:
    raw = "patient synthetic-patient-demo MRN-123456789 note=seen"
    cleaned = scrub_phi_surface(raw)
    assert "synthetic-patient-demo" not in cleaned
    assert "MRN-123456789" not in cleaned
    assert "[REDACTED-PATIENT]" in cleaned
    assert "[REDACTED-MRN]" in cleaned


def test_scrub_fixture_clinician_name() -> None:
    raw = "actor Dr. Riley Radiologist accessed record"
    cleaned = scrub_phi_surface(raw)
    assert "Dr. Riley Radiologist" not in cleaned
    assert "[REDACTED-NAME]" in cleaned
