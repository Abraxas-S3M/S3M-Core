"""Da Vinci CRD CDS Hooks discovery and order-select cards."""

from __future__ import annotations

from src.medical.payer.da_vinci.crd import CRD_HOOK_ID, CRD_SERVICE_ID


def test_cds_hooks_discovery_lists_order_select(payer_service) -> None:
    doc = payer_service.cds_hooks_discovery()
    services = doc["services"]
    assert any(s["id"] == CRD_SERVICE_ID and s["hook"] == CRD_HOOK_ID for s in services)


def test_order_select_returns_documentation_cards_only(payer_service, payer_principal) -> None:
    result = payer_service.invoke_cds_hook(
        payload={
            "hook": CRD_HOOK_ID,
            "context": {"patientId": "synthetic"},
            "draftOrders": [{"resourceType": "ServiceRequest"}],
        },
        principal=payer_principal,
        patient_ref="patient-demo-payer",
    )
    cards = result["cards"]
    assert cards
    for card in cards:
        assert card.get("indicator") == "info"
        detail = (card.get("detail") or "") + (card.get("summary") or "")
        assert "denied" not in detail.lower()
        assert "not covered" not in detail.lower()
