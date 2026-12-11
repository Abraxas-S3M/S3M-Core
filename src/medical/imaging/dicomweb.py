"""DICOMweb client (QIDO-RS, WADO-RS) — synthetic operator PACS; tests use recorded JSON only."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlencode, urljoin

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[3]
_INTEROP_CONFIG = _REPO_ROOT / "configs" / "medical" / "imaging_interop.yaml"
_DICOM_TAG = {
    "StudyInstanceUID": "0020000D",
    "PatientID": "00100020",
    "StudyDate": "00080020",
    "StudyTime": "00080030",
    "ModalitiesInStudy": "00080061",
    "StudyDescription": "00081030",
    "AccessionNumber": "00200010",
    "SeriesInstanceUID": "0020000E",
    "SOPInstanceUID": "00080018",
}


@dataclass(frozen=True)
class DicomWebConfig:
    base_url: str
    enabled: bool = False

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "DicomWebConfig":
        base = str(row.get("base_url") or "").rstrip("/")
        if not base:
            raise ValueError("dicomweb.base_url required")
        return cls(base_url=base, enabled=bool(row.get("enabled")))


def load_imaging_interop_config(
    path: Optional[Path] = None,
) -> Dict[str, Any]:
    cfg_path = path or _INTEROP_CONFIG
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("imaging_interop config must be a mapping")
    return raw


def load_dicomweb_config(path: Optional[Path] = None) -> DicomWebConfig:
    raw = load_imaging_interop_config(path)
    dicom = raw.get("dicomweb") or {}
    if not isinstance(dicom, dict):
        raise ValueError("dicomweb section must be a mapping")
    return DicomWebConfig.from_mapping(dicom)


HttpFetcher = Callable[[str, str, Optional[Dict[str, str]]], Any]


def _first_value(tag_obj: Any) -> Optional[str]:
    if not isinstance(tag_obj, dict):
        return None
    values = tag_obj.get("Value")
    if not values:
        return None
    first = values[0]
    return str(first) if first is not None else None


def _tag_value(study: Mapping[str, Any], keyword: str) -> Optional[str]:
    tag = _DICOM_TAG.get(keyword)
    if not tag:
        return None
    return _first_value(study.get(tag))


@dataclass(frozen=True)
class MappedImagingStudy:
    """FHIR ImagingStudy-aligned projection from DICOMweb QIDO JSON (synthetic rehearsal)."""

    study_instance_uid: str
    patient_id: str
    study_date: Optional[str]
    study_time: Optional[str]
    modality: str
    description: Optional[str]
    accession_number: Optional[str]
    draft_notice: str = "DRAFT — clinician review required"

    def to_fhir_imaging_study_dict(self) -> Dict[str, Any]:
        started = None
        if self.study_date:
            started = self.study_date
            if self.study_time and len(self.study_time) >= 4:
                started = f"{self.study_date}T{self.study_time[:2]}:{self.study_time[2:4]}:00"
        identifier = []
        if self.accession_number:
            identifier.append({"system": "urn:medx:synthetic:accession", "value": self.accession_number})
        return {
            "resourceType": "ImagingStudy",
            "status": "available",
            "identifier": identifier,
            "subject": {"reference": f"Patient/{self.patient_id}"},
            "started": started,
            "modality": [{"code": self.modality}],
            "description": self.description or "Synthetic imaging study",
            "uid": self.study_instance_uid,
            "note": [{"text": self.draft_notice}],
        }


def map_dicomweb_study_to_imaging_study(study: Mapping[str, Any]) -> MappedImagingStudy:
    uid = _tag_value(study, "StudyInstanceUID")
    patient_id = _tag_value(study, "PatientID")
    if not uid or not patient_id:
        raise ValueError("StudyInstanceUID and PatientID required in DICOMweb study JSON")
    modality = _tag_value(study, "ModalitiesInStudy") or "OT"
    return MappedImagingStudy(
        study_instance_uid=uid,
        patient_id=patient_id,
        study_date=_tag_value(study, "StudyDate"),
        study_time=_tag_value(study, "StudyTime"),
        modality=modality,
        description=_tag_value(study, "StudyDescription"),
        accession_number=_tag_value(study, "AccessionNumber"),
    )


@dataclass
class QidoQueryParams:
    """QIDO-RS query parameters (keyword attributes per PS3.18)."""

    patient_id: Optional[str] = None
    study_instance_uid: Optional[str] = None
    modality: Optional[str] = None
    accession_number: Optional[str] = None
    includefield: Sequence[str] = field(default_factory=tuple)
    limit: Optional[int] = None
    offset: Optional[int] = None
    fuzzymatching: Optional[bool] = None

    def to_query_pairs(self) -> List[tuple[str, str]]:
        pairs: List[tuple[str, str]] = []
        if self.patient_id:
            pairs.append(("PatientID", self.patient_id))
        if self.study_instance_uid:
            pairs.append(("StudyInstanceUID", self.study_instance_uid))
        if self.modality:
            pairs.append(("ModalitiesInStudy", self.modality))
        if self.accession_number:
            pairs.append(("AccessionNumber", self.accession_number))
        for field_name in self.includefield:
            pairs.append(("includefield", field_name))
        if self.limit is not None:
            pairs.append(("limit", str(self.limit)))
        if self.offset is not None:
            pairs.append(("offset", str(self.offset)))
        if self.fuzzymatching is not None:
            pairs.append(("fuzzymatching", "true" if self.fuzzymatching else "false"))
        return pairs


def build_qido_studies_url(base_url: str, params: QidoQueryParams) -> str:
    base = base_url.rstrip("/") + "/"
    path = urljoin(base, "studies")
    pairs = params.to_query_pairs()
    if not pairs:
        return path
    return f"{path}?{urlencode(pairs, doseq=True)}"


def build_wado_instance_url(
    base_url: str,
    *,
    study_instance_uid: str,
    series_instance_uid: str,
    sop_instance_uid: str,
    accept: Optional[str] = None,
) -> str:
    if not all((study_instance_uid, series_instance_uid, sop_instance_uid)):
        raise ValueError("study, series, and instance UIDs required for WADO-RS")
    base = base_url.rstrip("/") + "/"
    segments = [
        "studies",
        study_instance_uid,
        "series",
        series_instance_uid,
        "instances",
        sop_instance_uid,
    ]
    path = urljoin(base, "/".join(segments))
    if accept:
        return f"{path}?{urlencode({'accept': accept})}"
    return path


def load_recorded_qido_studies_fixture(
    fixture_name: str = "dicomweb_qido_studies_v1.json",
) -> List[Dict[str, Any]]:
    path = _REPO_ROOT / "fixtures" / "medical" / "imaging" / fixture_name
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("recorded QIDO fixture must be a JSON array")
    return payload


@dataclass
class DicomWebClient:
    """Injectable HTTP transport — production uses operator egress; pytest uses recordings."""

    config: DicomWebConfig
    http_fetch: Optional[HttpFetcher] = None

    def qido_search_studies(self, params: QidoQueryParams) -> List[MappedImagingStudy]:
        if not self.config.enabled and self.http_fetch is None:
            raise RuntimeError("DICOMweb disabled — operator must enable imaging_interop.dicomweb")
        url = build_qido_studies_url(self.config.base_url, params)
        raw_rows = self._fetch_json(url)
        studies: List[MappedImagingStudy] = []
        for row in raw_rows:
            studies.append(map_dicomweb_study_to_imaging_study(row))
        return studies

    def wado_instance_url(
        self,
        *,
        study_instance_uid: str,
        series_instance_uid: str,
        sop_instance_uid: str,
        accept: str = "application/dicom",
    ) -> str:
        return build_wado_instance_url(
            self.config.base_url,
            study_instance_uid=study_instance_uid,
            series_instance_uid=series_instance_uid,
            sop_instance_uid=sop_instance_uid,
            accept=accept,
        )

    def _fetch_json(self, url: str) -> List[Dict[str, Any]]:
        if self.http_fetch is None:
            raise RuntimeError("http_fetch required for live DICOMweb retrieval")
        body = self.http_fetch("GET", url, {"Accept": "application/dicom+json"})
        if isinstance(body, str):
            parsed = json.loads(body)
        else:
            parsed = body
        if isinstance(parsed, dict) and "error" in parsed:
            raise RuntimeError(str(parsed["error"]))
        if not isinstance(parsed, list):
            raise ValueError("QIDO studies response must be a JSON array")
        return parsed


def recorded_qido_http_fetcher(
    fixture_name: str = "dicomweb_qido_studies_v1.json",
) -> HttpFetcher:
    """Filter recorded studies client-side to mirror QIDO query semantics in tests."""
    rows = load_recorded_qido_studies_fixture(fixture_name)

    def _fetch(method: str, url: str, headers: Optional[Dict[str, str]]) -> List[Dict[str, Any]]:
        _ = (method, headers)
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(url)
        if not parsed.path.rstrip("/").endswith("/studies"):
            raise RuntimeError(f"unexpected QIDO path: {parsed.path}")
        qs = parse_qs(parsed.query)
        patient_id = (qs.get("PatientID") or [None])[0]
        study_uid = (qs.get("StudyInstanceUID") or [None])[0]
        modality = (qs.get("ModalitiesInStudy") or [None])[0]
        accession = (qs.get("AccessionNumber") or [None])[0]
        filtered: List[Dict[str, Any]] = []
        for row in rows:
            mapped = map_dicomweb_study_to_imaging_study(row)
            if patient_id and mapped.patient_id != patient_id:
                continue
            if study_uid and mapped.study_instance_uid != study_uid:
                continue
            if modality and mapped.modality != modality:
                continue
            if accession and mapped.accession_number != accession:
                continue
            filtered.append(row)
        limit_raw = (qs.get("limit") or [None])[0]
        if limit_raw is not None:
            filtered = filtered[: int(limit_raw)]
        return filtered

    return _fetch
