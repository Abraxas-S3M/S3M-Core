"""Before/after baseline explanations — contributor-linked deltas for Change Brief reuse."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence

from src.medical.pet.observation_models import VersionedNumericObservation


def _contrib(obs: VersionedNumericObservation) -> Dict[str, Any]:
    return {
        "observation_key": obs.observation_key,
        "revision_id": obs.revision_id,
        "source_id": obs.source_id,
        "effective_at": obs.effective_at,
        "value": str(obs.value),
        "unit": obs.unit,
        "method_code": obs.method_code,
        "device_id": obs.device_id,
    }


def explain_baseline_change(
    *,
    before_eligible: Sequence[VersionedNumericObservation],
    after_eligible: Sequence[VersionedNumericObservation],
    before_median: Optional[str],
    after_median: Optional[str],
    trigger: str,
) -> Dict[str, Any]:
    """Link exact observation revisions that moved descriptive stats."""
    before_map = {o.observation_key: o for o in before_eligible}
    after_map = {o.observation_key: o for o in after_eligible}
    added_keys = sorted(set(after_map) - set(before_map))
    removed_keys = sorted(set(before_map) - set(after_map))
    changed: List[Dict[str, Any]] = []
    for key in sorted(set(before_map) & set(after_map)):
        b = before_map[key]
        a = after_map[key]
        if b.revision_id != a.revision_id or b.value != a.value or b.lifecycle != a.lifecycle:
            changed.append(
                {
                    "observation_key": key,
                    "before": _contrib(b),
                    "after": _contrib(a),
                    "value_delta": str(a.value - b.value),
                }
            )

    median_delta = None
    if before_median is not None and after_median is not None:
        median_delta = str(Decimal(after_median) - Decimal(before_median))

    narrative_parts: List[str] = []
    if changed:
        narrative_parts.append(
            f"{len(changed)} observation(s) revised at checkpoint ({trigger})."
        )
    if added_keys:
        narrative_parts.append(f"{len(added_keys)} late or new observation(s) included.")
    if removed_keys:
        narrative_parts.append(f"{len(removed_keys)} observation(s) excluded or withdrawn.")
    if median_delta is not None and median_delta != "0":
        narrative_parts.append(f"Median shifted by {median_delta} in original units.")

    return {
        "trigger": trigger,
        "summary": " ".join(narrative_parts) if narrative_parts else "No material baseline change.",
        "median_before": before_median,
        "median_after": after_median,
        "median_delta": median_delta,
        "revised_observations": changed,
        "added_observation_keys": added_keys,
        "removed_observation_keys": removed_keys,
        "change_brief_hint": {
            "reuse_change_brief": bool(changed or added_keys or removed_keys),
            "reason": "longitudinal_baseline_correction",
        },
    }