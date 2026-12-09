"""Approved future imaging viewer connector — contract only; no live OHIF/MONAI I/O."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, Optional

from src.medical.integrations.base import IntegrationContract, MedxIntegrationInterface
from src.medical.integrations.catalog import get_integration_registry
from src.medical.workflow.principal import MedxWorkflowPrincipal

from src.medical.imaging.access import AccessDecision, verify_imaging_entity_access


@dataclass(frozen=True)
class AuthorizedStudyReference:
    """Opaque handle a future approved viewer may consume after operator admission."""

    study_key: str
    patient_id: str
    source_system: str
    connector_id: str
    authorization_token_stub: str
    viewer_url: Optional[str]
    live_connection: bool
    access: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "study_key": self.study_key,
            "patient_id": self.patient_id,
            "source_system": self.source_system,
            "connector_id": self.connector_id,
            "authorization_token_stub": self.authorization_token_stub,
            "viewer_url": self.viewer_url,
            "live_connection": self.live_connection,
            "access": self.access,
            "mode": "authorized_reference_stub",
        }


class ImagingViewerConnector(ABC):
    """Future OHIF-class viewer adapter — studies are never opened without principal checks."""

    connector_id: str

    @abstractmethod
    def staged_contract(self) -> IntegrationContract:
        ...

    @abstractmethod
    def build_authorized_study_reference(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        study_key: str,
        patient_id: str,
        source_system: str,
        patient_binding_verified: bool,
    ) -> AuthorizedStudyReference:
        ...


class OhifStagingConnector(ImagingViewerConnector):
    connector_id = "ohif"

    def staged_contract(self) -> IntegrationContract:
        for iface in get_integration_registry():
            c = iface.contract()
            if c.integration_id == "ohif":
                return c
        raise RuntimeError("ohif integration not registered in catalog")

    def build_authorized_study_reference(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        study_key: str,
        patient_id: str,
        source_system: str,
        patient_binding_verified: bool,
    ) -> AuthorizedStudyReference:
        access = verify_imaging_entity_access(
            principal=principal,
            bound_patient_id=patient_id,
            patient_binding_verified=patient_binding_verified,
            source_system=source_system,
        )
        stub = f"ohif-stub::{study_key}::{principal.actor_id}"
        return AuthorizedStudyReference(
            study_key=study_key,
            patient_id=patient_id,
            source_system=source_system,
            connector_id=self.connector_id,
            authorization_token_stub=stub if access.allowed else "denied",
            viewer_url=None,
            live_connection=False,
            access=access.to_dict(),
        )


class MonaiStagingConnector(ImagingViewerConnector):
    """MONAI inference path remains disabled — reference stub for audit alignment only."""

    connector_id = "monai"

    def staged_contract(self) -> IntegrationContract:
        for iface in get_integration_registry():
            c = iface.contract()
            if c.integration_id == "monai":
                return c
        raise RuntimeError("monai integration not registered in catalog")

    def build_authorized_study_reference(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        study_key: str,
        patient_id: str,
        source_system: str,
        patient_binding_verified: bool,
    ) -> AuthorizedStudyReference:
        access = verify_imaging_entity_access(
            principal=principal,
            bound_patient_id=patient_id,
            patient_binding_verified=patient_binding_verified,
            source_system=source_system,
        )
        # Mission: MONAI auto_execute stays false — never imply inference ran.
        stub = f"monai-disabled::{study_key}"
        return AuthorizedStudyReference(
            study_key=study_key,
            patient_id=patient_id,
            source_system=source_system,
            connector_id=self.connector_id,
            authorization_token_stub=stub if access.allowed else "denied",
            viewer_url=None,
            live_connection=False,
            access=access.to_dict(),
        )


def get_ohif_connector() -> OhifStagingConnector:
    return OhifStagingConnector()


def connector_snapshot() -> Dict[str, Any]:
    ohif = OhifStagingConnector().staged_contract().to_dict()
    monai = MonaiStagingConnector().staged_contract().to_dict()
    return {
        "inference_enabled": False,
        "external_viewer_connection": False,
        "connectors": {"ohif": ohif, "monai": monai},
        "auto_execute_any": False,
    }