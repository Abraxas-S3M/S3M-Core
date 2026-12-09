"""Load approved cohort and query-template registry — authoritative bounded research surface."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

from src.medical.federated_research.constants import APPROVED_COHORT_REGISTRY_VERSION


@dataclass(frozen=True)
class QueryTemplate:
    template_id: str
    description: str
    permitted_aggregates: Tuple[str, ...]
    combine_rule: str
    mean_combine_rule: str


@dataclass(frozen=True)
class ApprovedCohort:
    cohort_id: str
    revision: str
    description: str
    inclusion_synthetic_flags: Tuple[str, ...]
    approved_query_templates: Tuple[str, ...]
    default_outcome_definition: str
    approved_dimensions: Tuple[str, ...]


@dataclass(frozen=True)
class CohortRegistry:
    registry_version: str
    cohorts: Dict[str, ApprovedCohort]
    query_templates: Dict[str, QueryTemplate]

    def cohort(self, cohort_id: str) -> ApprovedCohort:
        if cohort_id not in self.cohorts:
            raise KeyError(f"cohort {cohort_id!r} not in approved registry {self.registry_version}")
        return self.cohorts[cohort_id]

    def query_template(self, template_id: str) -> QueryTemplate:
        if template_id not in self.query_templates:
            raise KeyError(f"query template {template_id!r} not approved")
        return self.query_templates[template_id]

    def validate_run_request(
        self,
        *,
        cohort_id: str,
        cohort_revision: str,
        template_id: str,
        dimensions: Dict[str, str],
    ) -> Optional[str]:
        cohort = self.cohort(cohort_id)
        if cohort.revision != cohort_revision:
            return f"cohort revision {cohort_revision!r} does not match approved {cohort.revision!r}"
        if template_id not in cohort.approved_query_templates:
            return f"template {template_id!r} not approved for cohort {cohort_id!r}"
        extra = set(dimensions) - set(cohort.approved_dimensions)
        if extra:
            return f"dimensions {sorted(extra)!r} are not in approved set"
        for required in cohort.approved_dimensions:
            if required not in dimensions:
                return f"missing required dimension {required!r}"
        return None


def _parse_registry(raw: Dict[str, Any]) -> CohortRegistry:
    cohorts: Dict[str, ApprovedCohort] = {}
    for item in raw.get("cohorts") or []:
        cid = str(item["cohort_id"])
        cohorts[cid] = ApprovedCohort(
            cohort_id=cid,
            revision=str(item["revision"]),
            description=str(item.get("description") or ""),
            inclusion_synthetic_flags=tuple(str(f) for f in item.get("inclusion_synthetic_flags") or []),
            approved_query_templates=tuple(str(t) for t in item.get("approved_query_templates") or []),
            default_outcome_definition=str(item.get("default_outcome_definition") or ""),
            approved_dimensions=tuple(str(d) for d in item.get("approved_dimensions") or []),
        )
    templates: Dict[str, QueryTemplate] = {}
    for tid, body in (raw.get("query_templates") or {}).items():
        templates[str(tid)] = QueryTemplate(
            template_id=str(tid),
            description=str(body.get("description") or ""),
            permitted_aggregates=tuple(str(a) for a in body.get("permitted_aggregates") or []),
            combine_rule=str(body.get("combine_rule") or ""),
            mean_combine_rule=str(body.get("mean_combine_rule") or ""),
        )
    return CohortRegistry(
        registry_version=str(raw.get("registry_version") or APPROVED_COHORT_REGISTRY_VERSION),
        cohorts=cohorts,
        query_templates=templates,
    )


def load_cohort_registry(path: Optional[Path] = None) -> CohortRegistry:
    cfg = path or Path(
        (os.environ.get("S3M_MEDX_FEDERATED_COHORT_REGISTRY") or "configs/medical/federated_research_cohorts_v1.yaml").strip()
    )
    if not cfg.is_file():
        raise FileNotFoundError(f"approved cohort registry missing: {cfg}")
    raw = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    return _parse_registry(raw)