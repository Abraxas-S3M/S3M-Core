"""FHIR backend contracts — Medplum primary; HAPI reference; synthetic-only Phase 2."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict

from src.medical.config import load_fhir_backend_config
from src.medical.fhir.synthetic import SyntheticPatientBundle, generate_synthetic_bundle


@dataclass(frozen=True)
class FhirBackendDescriptor:
    backend_id: str
    pinned_commit: str
    license: str
    role: str
    live_connection: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "backend_id": self.backend_id,
            "pinned_commit": self.pinned_commit,
            "license": self.license,
            "role": self.role,
            "live_connection": self.live_connection,
        }


class FhirBackend(ABC):
    """Read-only FHIR access for synthetic Patient 360 — no outbound clinical network."""

    @abstractmethod
    def descriptor(self) -> FhirBackendDescriptor:
        ...

    @abstractmethod
    def read_synthetic_bundle(self, *, seed: int) -> SyntheticPatientBundle:
        ...

    def intake_interface_target(self) -> str:
        """Phase 2 designation for staging adapters (Medplum) feeding bundle intake."""
        cfg = load_fhir_backend_config().get("bundle_intake") or {}
        return str(cfg.get("interface_target") or "medplum")


class MedplumSyntheticBackend(FhirBackend):
    """Medplum-aligned contract; serves in-process synthetic bundles until server admission."""

    def descriptor(self) -> FhirBackendDescriptor:
        cfg = load_fhir_backend_config().get("primary_backend") or {}
        return FhirBackendDescriptor(
            backend_id=str(cfg.get("id") or "medplum"),
            pinned_commit=str(cfg.get("pinned_commit") or ""),
            license=str(cfg.get("license") or ""),
            role="primary_fhir_staging",
            live_connection=False,
        )

    def read_synthetic_bundle(self, *, seed: int) -> SyntheticPatientBundle:
        return generate_synthetic_bundle(seed)


class HapiFhirReferenceBackend(FhirBackend):
    """Enterprise interoperability reference — not wired to runtime in Phase 2."""

    def descriptor(self) -> FhirBackendDescriptor:
        cfg = load_fhir_backend_config().get("alternate_reference") or {}
        return FhirBackendDescriptor(
            backend_id=str(cfg.get("id") or "hapi_fhir"),
            pinned_commit=str(cfg.get("pinned_commit") or ""),
            license=str(cfg.get("license") or ""),
            role=str(cfg.get("role") or "reference"),
            live_connection=False,
        )

    def read_synthetic_bundle(self, *, seed: int) -> SyntheticPatientBundle:
        return generate_synthetic_bundle(seed)


def get_primary_fhir_backend() -> FhirBackend:
    from src.medical.fhir.medplum_staging_backend import MedplumStagingFhirBackend, resolve_runtime_backend_id

    runtime = resolve_runtime_backend_id()
    if runtime == "medplum_staging":
        return MedplumStagingFhirBackend()
    cfg = load_fhir_backend_config()
    primary_id = str((cfg.get("primary_backend") or {}).get("id") or "medplum")
    if primary_id == "hapi_fhir":
        return HapiFhirReferenceBackend()
    return MedplumSyntheticBackend()


def fhir_backend_summary() -> Dict[str, Any]:
    from src.medical.fhir.staging_config import connector_enabled, load_fhir_staging_local_config

    primary = get_primary_fhir_backend().descriptor().to_dict()
    alt = HapiFhirReferenceBackend().descriptor().to_dict()
    synthetic = load_fhir_backend_config().get("synthetic_mode") or {}
    staging = load_fhir_staging_local_config()
    future = staging.get("future_hospital_endpoint") or {}
    from src.medical.fhir.medplum_staging_backend import resolve_runtime_backend_id

    return {
        "runtime_backend": resolve_runtime_backend_id(),
        "primary": primary,
        "alternate_reference": alt,
        "synthetic_mode": synthetic,
        "execution_enabled": bool(load_fhir_backend_config().get("execution_enabled")),
        "staging_rehearsal": {
            "profile_id": str(staging.get("profile_id") or ""),
            "operational_status": str(staging.get("operational_status") or ""),
            "connector_enabled": connector_enabled(),
            "future_hospital_endpoint_enabled": bool(
                isinstance(future, dict) and future.get("enabled")
            ),
        },
    }
