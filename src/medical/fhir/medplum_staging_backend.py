"""Live Medplum staging FHIR backend for synthetic Synthea cohort rehearsal only."""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional

from src.medical.config import load_fhir_backend_config
from src.medical.fhir.backend import FhirBackend, FhirBackendDescriptor
from src.medical.fhir.medplum_client import MedplumClientError, MedplumFhirClient, resolve_medplum_staging_settings
from src.medical.fhir.synthetic import SyntheticPatientBundle
from src.medical.inference_providers.transport import TransportFn


def resolve_runtime_backend_id(cfg: Optional[Mapping[str, Any]] = None) -> str:
    override = (os.environ.get("S3M_MEDX_FHIR_BACKEND") or "").strip()
    if override:
        return override
    doc = dict(cfg or load_fhir_backend_config())
    return str(doc.get("backend") or "fixtures")


def synthea_patient_id_for_seed(seed: int, cfg: Optional[Mapping[str, Any]] = None) -> str:
    doc = dict(cfg or load_fhir_backend_config())
    block = doc.get("medplum_staging") or {}
    cohort = block.get("synthea_cohort") or {}
    prefix = str(cohort.get("patient_id_prefix") or "synthea-mx24")
    resolution = block.get("patient_resolution") or {}
    modulus = int(resolution.get("seed_modulus") or cohort.get("population") or 200)
    slot = int(seed) % max(modulus, 1)
    return f"{prefix}-{slot:04d}"


def bundle_to_synthetic_patient(bundle: Dict[str, Any], *, seed: int, patient_id: str) -> SyntheticPatientBundle:
    entries = bundle.get("entry") or []
    patient_resource_id = patient_id
    for entry in entries:
        res = (entry or {}).get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "Patient":
            patient_resource_id = str(res.get("id") or patient_id)
            break
    collection = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": list(entries),
    }
    return SyntheticPatientBundle(seed=seed, patient_id=patient_resource_id, bundle=collection)


class MedplumStagingFhirBackend(FhirBackend):
    """Operator Medplum stack — reads Synthea-loaded synthetic patients over FHIR REST."""

    def __init__(
        self,
        *,
        client: Optional[MedplumFhirClient] = None,
        transport: Optional[TransportFn] = None,
        cfg: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self._cfg = dict(cfg or load_fhir_backend_config())
        self._client = client
        self._transport = transport
        self._live: Optional[bool] = None

    def _get_client(self) -> MedplumFhirClient:
        if self._client is not None:
            return self._client
        settings = resolve_medplum_staging_settings(self._cfg)
        self._client = MedplumFhirClient.from_settings(settings, transport=self._transport)
        self._live = True
        return self._client

    def descriptor(self) -> FhirBackendDescriptor:
        cfg = self._cfg.get("primary_backend") or {}
        live = self._live
        if live is None and self._transport is not None:
            live = True
        if live is None:
            try:
                resolve_medplum_staging_settings(self._cfg)
                live = True
            except MedplumClientError:
                live = False
        return FhirBackendDescriptor(
            backend_id="medplum_staging",
            pinned_commit=str(cfg.get("pinned_commit") or ""),
            license=str(cfg.get("license") or "Apache-2.0"),
            role="live_synthetic_fhir_staging",
            live_connection=bool(live),
        )

    def read_synthetic_bundle(self, *, seed: int) -> SyntheticPatientBundle:
        patient_logical_id = synthea_patient_id_for_seed(seed, self._cfg)
        client = self._get_client()
        bundle = client.read_patient_everything(patient_logical_id)
        return bundle_to_synthetic_patient(bundle, seed=seed, patient_id=patient_logical_id)
