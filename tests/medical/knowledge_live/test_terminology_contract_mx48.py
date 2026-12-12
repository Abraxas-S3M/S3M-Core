"""Live terminology contract — runs only when MX-47 plugins and live egress are enabled."""

from __future__ import annotations

import os

import pytest

from src.medical.terminology.knowledge_plugins import mx47_plugins_available
from src.medical.terminology.service import terminology_live_egress_enabled


@pytest.mark.skipif(not mx47_plugins_available(), reason="MX-47 knowledge plugins not merged")
@pytest.mark.skipif(not terminology_live_egress_enabled(), reason="S3M_MEDX_KNOWLEDGE_LIVE not set")
def test_mesh_live_contract_smoke() -> None:
    if not os.environ.get("ICD_API_CLIENT_ID"):
        pytest.skip("terminology credentials not configured")
    from src.medical.terminology.service import get_terminology_service

    svc = get_terminology_service()
    concept = svc.lookup("mesh", "D003920")
    assert concept is not None