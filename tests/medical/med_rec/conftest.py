"""Isolated med_rec store, consent, and knowledge fixtures (MX-14)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService, get_knowledge_service
from src.medical.med_rec import knowledge_port as med_rec_knowledge
from src.medical.med_rec import patient_inputs_port as med_rec_patient_port
from src.medical.med_rec import service as med_rec_service_mod
from src.medical.med_rec.patient_inputs_port import DefaultPatientSupplementPort
from src.medical.med_rec.service import MedRecService, reset_med_rec_service_cache
from src.medical.med_rec.store import MedRecStore
from src.medical.patient_inputs.store import PatientInputsStore
from src.medical.platform_hooks import reset_audit_chain_for_tests
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping
from tests.medical._mx13_consent import seed_clinician_care_coordination
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport

_FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "medical" / "med_rec" / "synthetic_patient_mx14.json"
_PATIENT_ID = "syn-patient-mx14"


@pytest.fixture()
def med_rec_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[MedRecService]:
    monkeypatch.setenv("S3M_MEDX_MED_REC_DB", ":memory:")
    monkeypatch.setenv("S3M_MEDX_PATIENT_INPUTS_DB", ":memory:")
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(tmp_path / "lifecycle.db"))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    reset_access_lifecycle_cache()
    reset_med_rec_service_cache()
    reset_audit_chain_for_tests()
    med_rec_knowledge.reset_med_rec_knowledge_port_cache()
    med_rec_patient_port.reset_patient_supplement_port_cache()
    seed_clinician_care_coordination(
        db_path=str(tmp_path / "lifecycle.db"),
        clinician_actor="syn-clinician",
        patient_refs=(_PATIENT_ID, "synthetic"),
    )
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "knowledge_cache.db")
    connectors = build_connectors(platform=platform, egress=egress)
    knowledge = KnowledgeService(platform=platform, cache=cache, connectors=connectors)
    import src.medical.knowledge.service as knowledge_service_mod

    monkeypatch.setattr(knowledge_service_mod, "get_knowledge_service", lambda: knowledge)
    med_rec_knowledge.reset_med_rec_knowledge_port_cache()
    inputs_store = PatientInputsStore(":memory:")
    med_rec_patient_port.set_patient_supplement_port_for_tests(
        DefaultPatientSupplementPort(store=inputs_store)
    )
    store = MedRecStore(":memory:")
    svc = MedRecService(store=store)
    monkeypatch.setattr(med_rec_service_mod, "get_med_rec_service", lambda: svc)
    yield svc
    reset_med_rec_service_cache()
    med_rec_knowledge.reset_med_rec_knowledge_port_cache()
    med_rec_patient_port.reset_patient_supplement_port_cache()
    reset_access_lifecycle_cache()
    reset_audit_chain_for_tests()


def make_clinician() -> MedxWorkflowPrincipal:
    principal = principal_from_mapping(
        "syn-clinician",
        {
            "tenant_id": "synthetic-tenant-a",
            "capabilities": [MedxCapability.READ.value, MedxCapability.REVIEW.value],
            "patient_grants": ["*"],
            "source_grants": ["*"],
        },
        auth_source="test",
    )
    assert principal is not None
    return principal


def load_mx14_fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))
