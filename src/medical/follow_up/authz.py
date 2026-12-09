"""Authorization filters for follow-up inbox queries — clinician-owned visibility."""

from __future__ import annotations

from typing import List, Optional

from src.medical.follow_up.models import ClinicianObligation


def filter_obligations_for_viewer(
    obligations: List[ClinicianObligation],
    *,
    viewer_id: str,
    role: str,
) -> List[ClinicianObligation]:
    if role in ("auditor", "medx_demo"):
        return list(obligations)
    if role == "clinician":
        return [o for o in obligations if o.accountable_owner_id == viewer_id]
    return []


def can_accept_transfer(*, viewer_id: str, role: str, proposed_owner_id: str) -> bool:
    if viewer_id != proposed_owner_id:
        return False
    return role in ("clinician", "medx_demo")