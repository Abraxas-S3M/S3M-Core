"""Care plan YAML templates and FHIR export."""

from __future__ import annotations

from src.medical.care_plans.models import InstantiateCarePlanRequest
from src.medical.care_plans.service import CarePlansService
from src.medical.care_plans.templates import get_template, list_templates
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN, resolve_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _principal() -> MedxWorkflowPrincipal:
    principal = resolve_fixture_principal("demo-clinician", MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    return principal


def test_all_required_condition_templates_present() -> None:
    keys = {t.template_key for t in list_templates().values()}
    assert keys >= {"hypertension", "type_2_diabetes", "heart_failure", "copd", "post_deployment"}


def test_template_has_approver_and_version() -> None:
    tpl = get_template("hypertension")
    assert tpl.version >= 1
    assert tpl.approver_id


def test_instantiate_schedules_reminder_tasks(care_plans_env: CarePlansService) -> None:
    record = care_plans_env.instantiate(
        principal=_principal(),
        req=InstantiateCarePlanRequest(patient_id="syn-patient-cp-1", template_key="hypertension"),
        patient_id="syn-patient-cp-1",
    )
    assert record.template_key == "hypertension"
    assert record.goals
    linked = [t for t in record.tasks if t.reminder_rule_id]
    assert linked, "expected at least one reminder-backed task"
    fhir = record.to_fhir_bundle_entry()
    assert fhir["care_plan"]["resourceType"] == "CarePlan"
    assert fhir["goals"][0]["resourceType"] == "Goal"
