"""DTR QuestionnaireResponse cites Patient Evidence Twin sources."""

from __future__ import annotations

from src.medical.payer.dtr_citations import extract_pet_refs
from src.medical.payer.evidence_port import default_synthetic_pet_context
from src.medical.payer.models import DtrPopulateRequest
from tests.medical.payer.conftest import PATIENT


def test_dtr_answers_include_pet_citation_refs(payer_service, payer_principal) -> None:
    tenant, patient, feeds = default_synthetic_pet_context()
    result = payer_service.populate_dtr(
        DtrPopulateRequest(
            tenant_id=tenant,
            internal_patient_id=patient,
            granted_feed_ids=sorted(feeds),
        ),
        principal=payer_principal,
        patient_ref=PATIENT,
    )
    qr = result["questionnaire_response"]
    extension_refs = next(
        e["valueString"]
        for e in qr.get("extension", [])
        if e.get("url", "").endswith("dtr-citation-refs")
    )
    assert extension_refs.startswith("PET:")
    summary_item = next(i for i in qr["item"] if i["linkId"] == "clinical-evidence-summary")
    summary_text = summary_item["answer"][0]["valueString"]
    cited = extract_pet_refs(summary_text)
    assert cited
    allowed = set(extension_refs.split(","))
    assert cited.issubset(allowed)
