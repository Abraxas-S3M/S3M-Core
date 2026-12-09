"""Personal Baseline engine — descriptive, checkpointed, reproducible PET analytics."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Sequence

from src.medical.pet.analysis_policy import (
    PersonalBaselinePolicy,
    SeriesAnalysisPolicy,
    freshness_flags,
    load_personal_baseline_policy,
    span_covers_min_days,
)
from src.medical.pet.change_explanation import explain_baseline_change
from src.medical.pet.descriptive_stats import compute_descriptive_stats, gap_intervals
from src.medical.pet.observation_models import ObservationLifecycle, VersionedNumericObservation
from src.medical.pet.reconciliation import (
    ReconciliationResult,
    reconcile_observations,
    segment_by_method_device,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _stable_hash(payload: Dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class PersonalBaselineResult:
    patient_id: str
    measurement_code: str
    checkpoint_at: str
    policy_version: str
    status: str
    abstain_reason: Optional[str]
    stats: Optional[Dict[str, Any]]
    series_segments: List[Dict[str, Any]]
    coverage: Dict[str, Any]
    chart: Dict[str, Any]
    excluded: List[Dict[str, Any]]
    source_revisions: List[Dict[str, object]]
    content_hash: str
    prior_snapshot_hash: Optional[str]
    change_explanation: Optional[Dict[str, Any]]
    synthetic_label: str = "SYNTHETIC — NOT REAL PATIENT DATA"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "patient_id": self.patient_id,
            "measurement_code": self.measurement_code,
            "checkpoint_at": self.checkpoint_at,
            "policy_version": self.policy_version,
            "status": self.status,
            "abstain_reason": self.abstain_reason,
            "stats": self.stats,
            "series_segments": self.series_segments,
            "coverage": self.coverage,
            "chart": self.chart,
            "excluded_observations": self.excluded,
            "source_revisions": self.source_revisions,
            "content_hash": self.content_hash,
            "prior_snapshot_hash": self.prior_snapshot_hash,
            "change_explanation": self.change_explanation,
            "provenance": {
                "inference_executed": False,
                "engine": "pet_personal_baseline_descriptive_v1",
                "policy_version": self.policy_version,
                "source_revisions": self.source_revisions,
            },
            "synthetic_label": self.synthetic_label,
        }


class PersonalBaselineEngine:
    """Deterministic descriptive baseline for one measurement code at a checkpoint."""

    def __init__(self, policy: Optional[PersonalBaselinePolicy] = None) -> None:
        self._policy = policy or load_personal_baseline_policy()

    @property
    def policy(self) -> PersonalBaselinePolicy:
        return self._policy

    def compute(
        self,
        *,
        patient_id: str,
        observations: Sequence[VersionedNumericObservation],
        measurement_code: Optional[str] = None,
        checkpoint_at: Optional[str] = None,
        allows_source: Callable[[str], bool],
        prior_result: Optional[PersonalBaselineResult] = None,
        change_trigger: str = "recompute",
    ) -> PersonalBaselineResult:
        code = measurement_code or self._policy.default_measurement_code
        series_policy = self._policy.series_for(code)
        if series_policy is None:
            return self._abstain(
                patient_id=patient_id,
                measurement_code=code,
                checkpoint_at=checkpoint_at or _utc_now_iso(),
                reason="unknown_measurement_code",
            )

        ckpt = checkpoint_at or _utc_now_iso()
        recon = reconcile_observations(
            observations,
            checkpoint_at=ckpt,
            policy=series_policy,
            allows_source=allows_source,
        )
        unit_mismatch = self._detect_unit_incomparability(observations, series_policy)
        if unit_mismatch:
            return self._abstain(
                patient_id=patient_id,
                measurement_code=code,
                checkpoint_at=ckpt,
                reason=unit_mismatch,
                recon=recon,
                series_policy=series_policy,
            )

        segments_raw = segment_by_method_device(recon.eligible)
        split_for_method = len(segments_raw) > 1
        segments_payload: List[Dict[str, Any]] = []
        combined_rows: List[tuple[str, Decimal]] = []

        for ctx, seg_obs in segments_raw:
            rows = [(o.effective_at, o.value) for o in seg_obs]
            combined_rows.extend(rows)
            seg_stats = None
            if len(seg_obs) >= series_policy.min_eligible_count and span_covers_min_days(
                [o.effective_at for o in seg_obs], series_policy.min_time_span_days
            ):
                seg_stats = compute_descriptive_stats(rows)
            segments_payload.append(
                {
                    "method_code": ctx.get("method_code"),
                    "device_id": ctx.get("device_id"),
                    "observation_count": len(seg_obs),
                    "stats": seg_stats,
                    "method_or_device_change": split_for_method,
                    "points": [o.to_evidence_dict() for o in seg_obs],
                }
            )

        eligible_times = [o.effective_at for o in recon.eligible]
        coverage = {
            "eligible_count": len(recon.eligible),
            "min_eligible_count": series_policy.min_eligible_count,
            "min_time_span_days": series_policy.min_time_span_days,
            "time_span_days": self._span_days(eligible_times),
            "sparse_input": len(recon.eligible) < series_policy.min_eligible_count,
            "gaps": gap_intervals(eligible_times),
            "method_device_split": split_for_method,
        }

        if len(recon.eligible) < series_policy.min_eligible_count:
            return self._result(
                patient_id=patient_id,
                measurement_code=code,
                checkpoint_at=ckpt,
                series_policy=series_policy,
                status="abstain",
                abstain_reason="sparse_input",
                stats=None,
                segments=segments_payload,
                coverage=coverage,
                recon=recon,
                prior_result=prior_result,
                change_trigger=change_trigger,
            )

        if not span_covers_min_days(eligible_times, series_policy.min_time_span_days):
            return self._result(
                patient_id=patient_id,
                measurement_code=code,
                checkpoint_at=ckpt,
                series_policy=series_policy,
                status="abstain",
                abstain_reason="insufficient_time_span",
                stats=None,
                segments=segments_payload,
                coverage=coverage,
                recon=recon,
                prior_result=prior_result,
                change_trigger=change_trigger,
            )

        if split_for_method and not self._segments_comparable(segments_raw):
            return self._result(
                patient_id=patient_id,
                measurement_code=code,
                checkpoint_at=ckpt,
                series_policy=series_policy,
                status="abstain",
                abstain_reason="method_or_device_change_uncertain_comparability",
                stats=None,
                segments=segments_payload,
                coverage=coverage,
                recon=recon,
                prior_result=prior_result,
                change_trigger=change_trigger,
            )

        stats = compute_descriptive_stats(combined_rows)
        last_obs = recon.eligible[-1]
        coverage["freshness"] = freshness_flags(
            last_effective_at=last_obs.effective_at,
            last_received_at=last_obs.received_at,
            checkpoint_at=ckpt,
            policy=series_policy,
        )
        return self._result(
            patient_id=patient_id,
            measurement_code=code,
            checkpoint_at=ckpt,
            series_policy=series_policy,
            status="ok",
            abstain_reason=None,
            stats=stats,
            segments=segments_payload,
            coverage=coverage,
            recon=recon,
            prior_result=prior_result,
            change_trigger=change_trigger,
        )

    def _detect_unit_incomparability(
        self,
        observations: Sequence[VersionedNumericObservation],
        policy: SeriesAnalysisPolicy,
    ) -> Optional[str]:
        units = {o.unit for o in observations if o.loinc_code in policy.compatible_codes}
        bad = [u for u in units if u not in policy.compatible_units]
        if bad:
            return f"incompatible_units:{','.join(sorted(bad))}"
        return None

    def _segments_comparable(
        self,
        segments: Sequence[tuple[Dict[str, Optional[str]], Sequence[VersionedNumericObservation]]],
    ) -> bool:
        units = {o.unit for _, seg in segments for o in seg}
        return len(units) == 1

    def _span_days(self, effective_times: Sequence[str]) -> int:
        if len(effective_times) < 2:
            return 0
        from src.medical.pet.analysis_policy import _parse_iso

        ordered = sorted(_parse_iso(t) for t in effective_times)
        return (ordered[-1] - ordered[0]).days

    def _abstain(
        self,
        *,
        patient_id: str,
        measurement_code: str,
        checkpoint_at: str,
        reason: str,
        recon: Optional[ReconciliationResult] = None,
        series_policy: Optional[SeriesAnalysisPolicy] = None,
    ) -> PersonalBaselineResult:
        policy = series_policy or self._policy.series_for(measurement_code)
        if policy is None:
            raise ValueError("missing_series_policy")
        return self._result(
            patient_id=patient_id,
            measurement_code=measurement_code,
            checkpoint_at=checkpoint_at,
            series_policy=policy,
            status="abstain",
            abstain_reason=reason,
            stats=None,
            segments=[],
            coverage={"eligible_count": 0, "sparse_input": True},
            recon=recon or ReconciliationResult((), (), ()),
            prior_result=None,
            change_trigger="abstain",
        )

    def _result(
        self,
        *,
        patient_id: str,
        measurement_code: str,
        checkpoint_at: str,
        series_policy: SeriesAnalysisPolicy,
        status: str,
        abstain_reason: Optional[str],
        stats: Optional[Dict[str, Any]],
        segments: List[Dict[str, Any]],
        coverage: Dict[str, Any],
        recon: ReconciliationResult,
        prior_result: Optional[PersonalBaselineResult],
        change_trigger: str,
    ) -> PersonalBaselineResult:
        chart_points = [
            {
                "effective_at": o.effective_at,
                "value": float(o.value),
                "unit": o.unit,
                "observation_key": o.observation_key,
                "revision_id": o.revision_id,
                "source_id": o.source_id,
                "evidence_ref": f"observation:{o.revision_id}",
            }
            for o in recon.eligible
        ]
        chart = {
            "measurement_code": measurement_code,
            "display": series_policy.display,
            "unit": next(iter(series_policy.compatible_units), ""),
            "points": chart_points,
            "baseline_median": stats.get("median") if stats else None,
            "accessible_summary": self._chart_summary(status, stats, coverage, abstain_reason),
        }
        excluded = [
            {
                "reason": d.reason.value if d.reason else "unknown",
                "detail": d.detail,
                "observation": d.observation.to_evidence_dict(),
            }
            for d in recon.excluded
        ]
        body = {
            "patient_id": patient_id,
            "measurement_code": measurement_code,
            "checkpoint_at": checkpoint_at,
            "policy_version": self._policy.policy_version,
            "status": status,
            "stats": stats,
            "source_revisions": list(recon.source_revisions),
        }
        content_hash = _stable_hash(body)
        change_explanation = None
        prior_hash = None
        if prior_result is not None:
            prior_hash = prior_result.content_hash
            if prior_result.stats and stats:
                change_explanation = explain_baseline_change(
                    before_eligible=self._eligible_from_prior(prior_result),
                    after_eligible=recon.eligible,
                    before_median=prior_result.stats.get("median"),
                    after_median=stats.get("median"),
                    trigger=change_trigger,
                )
            elif prior_result.content_hash != content_hash:
                change_explanation = explain_baseline_change(
                    before_eligible=self._eligible_from_prior(prior_result),
                    after_eligible=recon.eligible,
                    before_median=prior_result.stats.get("median") if prior_result.stats else None,
                    after_median=stats.get("median") if stats else None,
                    trigger=change_trigger,
                )

        return PersonalBaselineResult(
            patient_id=patient_id,
            measurement_code=measurement_code,
            checkpoint_at=checkpoint_at,
            policy_version=self._policy.policy_version,
            status=status,
            abstain_reason=abstain_reason,
            stats=stats,
            series_segments=segments,
            coverage=coverage,
            chart=chart,
            excluded=excluded,
            source_revisions=list(recon.source_revisions),
            content_hash=content_hash,
            prior_snapshot_hash=prior_hash,
            change_explanation=change_explanation,
        )

    def _eligible_from_prior(self, prior: PersonalBaselineResult) -> List[VersionedNumericObservation]:
        out: List[VersionedNumericObservation] = []
        for seg in prior.series_segments:
            for p in seg.get("points") or []:
                if not isinstance(p, dict):
                    continue
                try:
                    out.append(
                        VersionedNumericObservation(
                            revision_id=str(p["revision_id"]),
                            observation_key=str(p["observation_key"]),
                            patient_id=prior.patient_id,
                            source_id=str(p["source_id"]),
                            source_revision_number=int(p.get("source_revision_number") or 1),
                            loinc_code=prior.measurement_code,
                            display=str(p.get("display") or prior.measurement_code),
                            value=Decimal(str(p["value"])),
                            unit=str(p["unit"]),
                            method_code=p.get("method_code"),
                            device_id=p.get("device_id"),
                            effective_at=str(p["effective_at"]),
                            received_at=str(p.get("received_at") or p["effective_at"]),
                            lifecycle=ObservationLifecycle.FINAL,
                            predecessor_revision_id=None,
                        )
                    )
                except (KeyError, ValueError, TypeError):
                    continue
        return out

    def _chart_summary(
        self,
        status: str,
        stats: Optional[Dict[str, Any]],
        coverage: Dict[str, Any],
        abstain_reason: Optional[str],
    ) -> str:
        if status != "ok" or not stats:
            return f"Baseline unavailable: {abstain_reason or 'not_computed'}."
        fresh = coverage.get("freshness") or {}
        flags: List[str] = []
        if coverage.get("sparse_input"):
            flags.append("sparse input")
        if fresh.get("stale_input"):
            flags.append("stale input")
        if fresh.get("late_result"):
            flags.append("late result")
        if coverage.get("method_device_split"):
            flags.append("method or device change in series")
        flag_text = f" Flags: {', '.join(flags)}." if flags else ""
        return (
            f"Median {stats['median']} (n={stats['observation_count']}, IQR {stats['iqr']})."
            f"{flag_text}"
        )