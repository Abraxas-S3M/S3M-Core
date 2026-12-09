"""Source-scoped imaging identities — stable keys for study/series/instance across revisions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


def source_scoped_key(source_system: str, local_id: str) -> str:
    """Mission: composite keys prevent cross-PACS collisions during federated review."""
    src = (source_system or "").strip()
    lid = (local_id or "").strip()
    if not src or not lid:
        raise ValueError("source_system and local_id required")
    return f"{src}::{lid}"


@dataclass(frozen=True)
class ImagingStudyIdentity:
    source_system: str
    local_id: str
    patient_id: str
    acquisition_time: str
    modality: str
    version: int
    patient_binding_verified: bool
    fhir_imaging_study_id: Optional[str] = None

    @property
    def study_key(self) -> str:
        return source_scoped_key(self.source_system, self.local_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "study_key": self.study_key,
            "source_system": self.source_system,
            "local_id": self.local_id,
            "patient_id": self.patient_id,
            "acquisition_time": self.acquisition_time,
            "modality": self.modality,
            "version": self.version,
            "patient_binding_verified": self.patient_binding_verified,
            "fhir_imaging_study_id": self.fhir_imaging_study_id,
        }


@dataclass(frozen=True)
class ImagingSeriesIdentity:
    source_system: str
    local_id: str
    study_key: str
    series_number: int
    modality: str
    version: int

    @property
    def series_key(self) -> str:
        return source_scoped_key(self.source_system, self.local_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "series_key": self.series_key,
            "study_key": self.study_key,
            "source_system": self.source_system,
            "local_id": self.local_id,
            "series_number": self.series_number,
            "modality": self.modality,
            "version": self.version,
        }


@dataclass(frozen=True)
class ImagingInstanceIdentity:
    source_system: str
    local_id: str
    series_key: str
    study_key: str
    sop_instance_uid: str
    version: int
    media_relative_path: Optional[str]
    thumbnail_relative_path: Optional[str]
    media_available: bool

    @property
    def instance_key(self) -> str:
        return source_scoped_key(self.source_system, self.local_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instance_key": self.instance_key,
            "series_key": self.series_key,
            "study_key": self.study_key,
            "source_system": self.source_system,
            "local_id": self.local_id,
            "sop_instance_uid": self.sop_instance_uid,
            "version": self.version,
            "media_available": self.media_available,
            "has_thumbnail": bool(self.thumbnail_relative_path),
        }


@dataclass(frozen=True)
class ReportRevisionIdentity:
    revision_id: str
    record_id: str
    revision_number: int
    study_key: str
    series_key: Optional[str]
    instance_key: Optional[str]
    committed_at: str
    superseded_by: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "revision_id": self.revision_id,
            "record_id": self.record_id,
            "revision_number": self.revision_number,
            "study_key": self.study_key,
            "series_key": self.series_key,
            "instance_key": self.instance_key,
            "committed_at": self.committed_at,
            "superseded_by": self.superseded_by,
        }