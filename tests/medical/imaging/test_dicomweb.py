"""DICOMweb QIDO query building and ImagingStudy mapping (MX-25)."""

from __future__ import annotations

import pytest

from src.medical.imaging.dicomweb import (
    DicomWebClient,
    DicomWebConfig,
    QidoQueryParams,
    build_qido_studies_url,
    build_wado_instance_url,
    load_recorded_qido_studies_fixture,
    map_dicomweb_study_to_imaging_study,
    recorded_qido_http_fetcher,
)


def test_build_qido_studies_url_orders_parameters() -> None:
    url = build_qido_studies_url(
        "http://orthanc.local/dicom-web",
        QidoQueryParams(
            patient_id="synthetic-patient-demo",
            study_instance_uid="1.2.3",
            includefield=("StudyDescription", "ModalitiesInStudy"),
            limit=25,
        ),
    )
    assert url.startswith("http://orthanc.local/dicom-web/studies?")
    assert "PatientID=synthetic-patient-demo" in url
    assert "StudyInstanceUID=1.2.3" in url
    assert url.count("includefield=") == 2
    assert "limit=25" in url


def test_build_wado_instance_url() -> None:
    url = build_wado_instance_url(
        "http://orthanc.local/dicom-web/",
        study_instance_uid="1.2.840",
        series_instance_uid="1.2.841",
        sop_instance_uid="1.2.842",
        accept="application/dicom",
    )
    assert "/studies/1.2.840/series/1.2.841/instances/1.2.842" in url
    assert "accept=application%2Fdicom" in url


def test_map_dicomweb_study_to_fhir_imaging_study() -> None:
    row = load_recorded_qido_studies_fixture()[0]
    mapped = map_dicomweb_study_to_imaging_study(row)
    fhir = mapped.to_fhir_imaging_study_dict()
    assert fhir["resourceType"] == "ImagingStudy"
    assert fhir["uid"] == mapped.study_instance_uid
    assert fhir["subject"]["reference"] == f"Patient/{mapped.patient_id}"
    assert fhir["modality"][0]["code"] == "CT"
    assert "DRAFT" in fhir["note"][0]["text"]


def test_recorded_qido_fetcher_filters_by_patient_and_study() -> None:
    cfg = DicomWebConfig(base_url="http://recorded.local/dicom-web", enabled=False)
    client = DicomWebClient(config=cfg, http_fetch=recorded_qido_http_fetcher())
    all_rows = client.qido_search_studies(QidoQueryParams(patient_id="synthetic-patient-demo"))
    assert len(all_rows) == 2
    one = client.qido_search_studies(
        QidoQueryParams(
            patient_id="synthetic-patient-demo",
            study_instance_uid="1.2.840.113619.2.55.3.604688776.237.1279126888.100",
        )
    )
    assert len(one) == 1
    assert one[0].accession_number == "SYN-ACC-2026-02"


def test_live_dicomweb_disabled_without_fetcher() -> None:
    cfg = DicomWebConfig(base_url="http://orthanc.local/dicom-web", enabled=False)
    client = DicomWebClient(config=cfg, http_fetch=None)
    with pytest.raises(RuntimeError, match="disabled"):
        client.qido_search_studies(QidoQueryParams(patient_id="x"))
