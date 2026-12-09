"""Cross-source Observation reconciliation — grants, withdrawal, duplicates, checkpoint."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from src.medical.pet.analysis_policy import SeriesAnalysisPolicy
from src.medical.pet.observation_models import (
    EligibilityDecision,
    ExclusionReason,
    ObservationLifecycle,
    VersionedNumericObservation,
)


def _parse_iso(ts: str) -> datetime:
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_withdrawn(lifecycle: ObservationLifecycle) -> bool:
    return lifecycle in (ObservationLifecycle.ENTERED_IN_ERROR, ObservationLifecycle.WITHDRAWN)


@dataclass(frozen=True)
class ReconciliationResult:
    eligible: Tuple[VersionedNumericObservation, ...]
    excluded: Tuple[EligibilityDecision, ...]
    source_revisions: Tuple[Dict[str, object], ...]


def reconcile_observations(
    observations: Sequence[VersionedNumericObservation],
    *,
    checkpoint_at: str,
    policy: SeriesAnalysisPolicy,
    allows_source: Callable[[str], bool],
) -> ReconciliationResult:
    """Deterministic eligibility pass — latest revision per observation_key wins."""
    ckpt = _parse_iso(checkpoint_at)
    tol = timedelta(hours=policy.duplicate_effective_tolerance_hours)

    latest_by_key: Dict[str, VersionedNumericObservation] = {}
    for obs in observations:
        if obs.loinc_code not in policy.compatible_codes:
            continue
        if obs.unit not in policy.compatible_units:
            continue
        if policy.compatible_method_codes and obs.method_code not in policy.compatible_method_codes:
            continue
        prev = latest_by_key.get(obs.observation_key)
        if prev is None or obs.source_revision_number > prev.source_revision_number:
            latest_by_key[obs.observation_key] = obs

    excluded: List[EligibilityDecision] = []
    candidates: List[VersionedNumericObservation] = []

    for obs in sorted(latest_by_key.values(), key=lambda o: (o.effective_at, o.observation_key)):
        if _parse_iso(obs.received_at) > ckpt:
            excluded.append(
                EligibilityDecision(
                    obs,
                    False,
                    ExclusionReason.AFTER_CHECKPOINT,
                    f"received_at {obs.received_at} after checkpoint {checkpoint_at}",
                )
            )
            continue
        if not allows_source(obs.source_id):
            excluded.append(
                EligibilityDecision(
                    obs,
                    False,
                    ExclusionReason.SOURCE_GRANT_DENIED,
                    f"principal denied source {obs.source_id}",
                )
            )
            continue
        if obs.meta.get("patient_reported") and not obs.meta.get("clinician_verified"):
            excluded.append(
                EligibilityDecision(
                    obs,
                    False,
                    ExclusionReason.PATIENT_REPORTED_UNREVIEWED,
                    "patient-reported evidence requires explicit clinician verification for verified-input calculations",
                )
            )
            continue
        if _is_withdrawn(obs.lifecycle):
            reason = (
                ExclusionReason.WITHDRAWN
                if obs.lifecycle == ObservationLifecycle.WITHDRAWN
                else ExclusionReason.ENTERED_IN_ERROR
            )
            excluded.append(EligibilityDecision(obs, False, reason, obs.lifecycle.value))
            continue
        if obs.loinc_code not in policy.compatible_codes:
            excluded.append(
                EligibilityDecision(obs, False, ExclusionReason.INCOMPATIBLE_CODE, obs.loinc_code)
            )
            continue
        if obs.unit not in policy.compatible_units:
            excluded.append(
                EligibilityDecision(obs, False, ExclusionReason.INCOMPATIBLE_UNIT, obs.unit)
            )
            continue
        if policy.compatible_method_codes and obs.method_code not in policy.compatible_method_codes:
            excluded.append(
                EligibilityDecision(obs, False, ExclusionReason.INCOMPATIBLE_METHOD, str(obs.method_code))
            )
            continue
        candidates.append(obs)

    # Same-source duplicate: identical effective, value, code — keep higher revision (already latest_by_key).
    seen_same_source: Dict[Tuple[str, str, str], str] = {}
    deduped: List[VersionedNumericObservation] = []
    for obs in candidates:
        key = (obs.source_id, obs.effective_at, str(obs.value))
        if key in seen_same_source:
            excluded.append(
                EligibilityDecision(
                    obs,
                    False,
                    ExclusionReason.DUPLICATE_SAME_SOURCE,
                    f"duplicate of {seen_same_source[key]}",
                )
            )
            continue
        seen_same_source[key] = obs.observation_key
        deduped.append(obs)

    # Cross-feed duplicate: same effective window, same value/code — deterministic source order.
    cross_groups: Dict[Tuple[str, str], List[VersionedNumericObservation]] = {}
    for obs in deduped:
        eff = _parse_iso(obs.effective_at)
        bucket = eff.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        group_key = (bucket, f"{obs.loinc_code}:{obs.value}")
        cross_groups.setdefault(group_key, []).append(obs)

    eligible: List[VersionedNumericObservation] = []
    for group in cross_groups.values():
        ordered = sorted(group, key=lambda o: (o.source_id, o.observation_key))
        eligible.append(ordered[0])
        for dup in ordered[1:]:
            eff_a = _parse_iso(ordered[0].effective_at)
            eff_b = _parse_iso(dup.effective_at)
            if abs(eff_a - eff_b) <= tol and dup.value == ordered[0].value:
                excluded.append(
                    EligibilityDecision(
                        dup,
                        False,
                        ExclusionReason.DUPLICATE_CROSS_FEED,
                        f"superseded by {ordered[0].observation_key} from {ordered[0].source_id}",
                    )
                )
            else:
                eligible.append(dup)

    eligible.sort(key=lambda o: (_parse_iso(o.effective_at), o.observation_key))
    source_revisions = tuple(
        sorted(
            (
                {
                    "source_id": o.source_id,
                    "revision_id": o.revision_id,
                    "source_revision_number": o.source_revision_number,
                }
                for o in eligible
            ),
            key=lambda r: (str(r["source_id"]), str(r["revision_id"])),
        )
    )
    return ReconciliationResult(
        eligible=tuple(eligible),
        excluded=tuple(excluded),
        source_revisions=source_revisions,
    )


def comparable_unit(obs_a: VersionedNumericObservation, obs_b: VersionedNumericObservation) -> bool:
    if obs_a.unit != obs_b.unit:
        return False
    if obs_a.unit_conversion or obs_b.unit_conversion:
        return obs_a.unit_conversion == obs_b.unit_conversion
    return True


def segment_by_method_device(
    series: Sequence[VersionedNumericObservation],
) -> List[Tuple[Dict[str, Optional[str]], List[VersionedNumericObservation]]]:
    """Split series when collection method or device changes — preserves provenance."""
    if not series:
        return []
    segments: List[Tuple[Dict[str, Optional[str]], List[VersionedNumericObservation]]] = []
    current_key = (series[0].method_code, series[0].device_id)
    current: List[VersionedNumericObservation] = [series[0]]
    for obs in series[1:]:
        key = (obs.method_code, obs.device_id)
        if key != current_key:
            segments.append(({"method_code": current_key[0], "device_id": current_key[1]}, current))
            current_key = key
            current = []
        current.append(obs)
    segments.append(({"method_code": current_key[0], "device_id": current_key[1]}, current))
    return segments


def values_for_stats(series: Sequence[VersionedNumericObservation]) -> List[Decimal]:
    return [o.value for o in series]