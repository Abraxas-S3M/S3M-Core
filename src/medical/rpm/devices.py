"""RPM device registry and reading normalization — FHIR Device/Observation shapes (synthetic only)."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Protocol


class AdapterKind(str, Enum):
    HEALTHKIT_EXPORT = "apple_healthkit_export"
    HEALTH_CONNECT_EXPORT = "android_health_connect_export"
    VENDOR_WEBHOOK = "generic_vendor_webhook"


@dataclass(frozen=True)
class LoincUcumBinding:
    """LOINC code with UCUM unit for RPM vital streams."""

    loinc: str
    display: str
    ucum: str


# IEEE 11073 / Open mHealth shorthand → internal LOINC+UCUM (synthetic mapping table).
IEEE_OPENMHEALTH_TO_LOINC: Dict[str, LoincUcumBinding] = {
    "ieee11073:150020": LoincUcumBinding("8867-4", "Heart rate", "/min"),
    "ieee11073:150021": LoincUcumBinding("2708-6", "Oxygen saturation", "%"),
    "ieee11073:150022": LoincUcumBinding("8480-6", "Systolic blood pressure", "mm[Hg]"),
    "ieee11073:150023": LoincUcumBinding("8462-4", "Diastolic blood pressure", "mm[Hg]"),
    "omh:blood_glucose": LoincUcumBinding("2339-0", "Glucose", "mg/dL"),
    "omh:body_weight": LoincUcumBinding("29463-7", "Body weight", "kg"),
    "healthkit:HKQuantityTypeIdentifierHeartRate": LoincUcumBinding("8867-4", "Heart rate", "/min"),
    "healthkit:HKQuantityTypeIdentifierOxygenSaturation": LoincUcumBinding("2708-6", "Oxygen saturation", "%"),
    "healthkit:HKQuantityTypeIdentifierBloodPressureSystolic": LoincUcumBinding("8480-6", "Systolic blood pressure", "mm[Hg]"),
    "healthconnect:HeartRate": LoincUcumBinding("8867-4", "Heart rate", "/min"),
    "healthconnect:OxygenSaturation": LoincUcumBinding("2708-6", "Oxygen saturation", "%"),
    "healthconnect:BloodGlucose": LoincUcumBinding("2339-0", "Glucose", "mg/dL"),
}


@dataclass
class RegisteredDevice:
    """FHIR Device-aligned synthetic registry row."""

    device_id: str
    patient_id: str
    manufacturer: str
    model: str
    serial_number: str
    status: str = "active"
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_fhir_device(self) -> Dict[str, Any]:
        return {
            "resourceType": "Device",
            "id": self.device_id,
            "status": self.status,
            "manufacturer": self.manufacturer,
            "deviceName": [{"name": self.model, "type": "model-name"}],
            "serialNumber": self.serial_number,
            "patient": {"reference": f"Patient/{self.patient_id}"},
            "extension": [{"url": "synthetic-meta", "valueString": json.dumps(self.meta, sort_keys=True)}],
        }


@dataclass
class NormalizedReading:
    """Numeric observation ready for drift and billing counters."""

    reading_id: str
    patient_id: str
    device_id: str
    loinc: str
    display: str
    value: float
    ucum: str
    effective_at: str
    received_at: str
    source_adapter: Optional[AdapterKind] = None
    raw_reference: Optional[str] = None

    def to_fhir_observation(self) -> Dict[str, Any]:
        return {
            "resourceType": "Observation",
            "id": self.reading_id,
            "status": "final",
            "code": {
                "coding": [{"system": "http://loinc.org", "code": self.loinc, "display": self.display}],
            },
            "subject": {"reference": f"Patient/{self.patient_id}"},
            "device": {"reference": f"Device/{self.device_id}"},
            "effectiveDateTime": self.effective_at,
            "valueQuantity": {"value": self.value, "unit": self.ucum, "system": "http://unitsofmeasure.org"},
            "meta": {"tag": [{"code": "DRAFT_SYNTHETIC", "display": "DRAFT — clinician review required"}]},
        }


class ReadingAdapter(Protocol):
    """Contract for vendor / mobile health exports — implementations must not call the network."""

    kind: AdapterKind

    def normalize(self, payload: Mapping[str, Any], *, patient_id: str, device_id: str) -> List[NormalizedReading]:
        ...


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _reading_id(*parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]
    return f"rpm-read-{digest}"


class HealthKitExportAdapter:
    """Parses synthetic Apple HealthKit JSON export batches."""

    kind = AdapterKind.HEALTHKIT_EXPORT

    def normalize(self, payload: Mapping[str, Any], *, patient_id: str, device_id: str) -> List[NormalizedReading]:
        received = _utc_now_iso()
        out: List[NormalizedReading] = []
        for row in payload.get("samples") or []:
            if not isinstance(row, dict):
                continue
            hk_type = str(row.get("type") or "")
            binding = IEEE_OPENMHEALTH_TO_LOINC.get(hk_type)
            if binding is None:
                continue
            try:
                value = float(row["value"])
            except (KeyError, TypeError, ValueError):
                continue
            effective = str(row.get("startDate") or row.get("date") or received)
            out.append(
                NormalizedReading(
                    reading_id=_reading_id(patient_id, device_id, binding.loinc, effective, str(value)),
                    patient_id=patient_id,
                    device_id=device_id,
                    loinc=binding.loinc,
                    display=binding.display,
                    value=value,
                    ucum=binding.ucum,
                    effective_at=effective,
                    received_at=received,
                    source_adapter=self.kind,
                    raw_reference=hk_type,
                )
            )
        return out


class HealthConnectExportAdapter:
    """Parses synthetic Android Health Connect export batches."""

    kind = AdapterKind.HEALTH_CONNECT_EXPORT

    def normalize(self, payload: Mapping[str, Any], *, patient_id: str, device_id: str) -> List[NormalizedReading]:
        received = _utc_now_iso()
        out: List[NormalizedReading] = []
        for row in payload.get("records") or []:
            if not isinstance(row, dict):
                continue
            hc_type = str(row.get("dataType") or "")
            binding = IEEE_OPENMHEALTH_TO_LOINC.get(hc_type) or IEEE_OPENMHEALTH_TO_LOINC.get(
                f"healthconnect:{hc_type}"
            )
            if binding is None:
                continue
            try:
                value = float(row.get("value") if "value" in row else row.get("count"))
            except (TypeError, ValueError):
                continue
            effective = str(row.get("time") or received)
            out.append(
                NormalizedReading(
                    reading_id=_reading_id(patient_id, device_id, binding.loinc, effective, str(value)),
                    patient_id=patient_id,
                    device_id=device_id,
                    loinc=binding.loinc,
                    display=binding.display,
                    value=value,
                    ucum=binding.ucum,
                    effective_at=effective,
                    received_at=received,
                    source_adapter=self.kind,
                    raw_reference=hc_type,
                )
            )
        return out


class VendorWebhookAdapter:
    """Signed vendor webhook — HMAC over canonical JSON (synthetic rehearsal)."""

    kind = AdapterKind.VENDOR_WEBHOOK

    def verify_signature(self, body: bytes, signature: str, secret: str) -> bool:
        if not secret or not signature:
            return False
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip().lower())

    def normalize(self, payload: Mapping[str, Any], *, patient_id: str, device_id: str) -> List[NormalizedReading]:
        received = _utc_now_iso()
        out: List[NormalizedReading] = []
        for row in payload.get("observations") or []:
            if not isinstance(row, dict):
                continue
            map_key = str(row.get("canonical_type") or row.get("type") or "")
            binding = IEEE_OPENMHEALTH_TO_LOINC.get(map_key)
            if binding is None:
                loinc = str(row.get("loinc") or "").strip()
                if not loinc:
                    continue
                binding = LoincUcumBinding(loinc, str(row.get("display") or loinc), str(row.get("unit") or "1"))
            try:
                value = float(row["value"])
            except (KeyError, TypeError, ValueError):
                continue
            effective = str(row.get("effective_at") or received)
            out.append(
                NormalizedReading(
                    reading_id=_reading_id(patient_id, device_id, binding.loinc, effective, str(value)),
                    patient_id=patient_id,
                    device_id=device_id,
                    loinc=binding.loinc,
                    display=binding.display,
                    value=value,
                    ucum=str(row.get("unit") or binding.ucum),
                    effective_at=effective,
                    received_at=received,
                    source_adapter=self.kind,
                    raw_reference=map_key or None,
                )
            )
        return out


def adapter_for(kind: AdapterKind) -> ReadingAdapter:
    if kind == AdapterKind.HEALTHKIT_EXPORT:
        return HealthKitExportAdapter()
    if kind == AdapterKind.HEALTH_CONNECT_EXPORT:
        return HealthConnectExportAdapter()
    return VendorWebhookAdapter()


def map_external_type(external_type: str) -> Optional[LoincUcumBinding]:
    return IEEE_OPENMHEALTH_TO_LOINC.get(external_type)


def validate_device_registration(
    *,
    manufacturer: str,
    model: str,
    serial_number: str,
) -> None:
    if not manufacturer.strip() or not model.strip() or not serial_number.strip():
        raise ValueError("device_fields_required")
    if len(serial_number) > 128:
        raise ValueError("serial_too_long")
