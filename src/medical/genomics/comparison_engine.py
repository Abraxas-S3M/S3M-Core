"""Compare curated releases against lab interpretation and prior receipts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from src.medical.genomics.comparison_policy import GenomicsComparisonPolicy, WatchOutcomeKind
from src.medical.genomics.evidence_foundation.mappings import resolved_patient_mapping
from src.medical.genomics.evidence_foundation.models import (
    CuratedEvidenceRelease,
    LabVariantInterpretation,
    VariantAssertion,
)


@dataclass(frozen=True)
class ComparisonContext:
    prior_curated_classification: Optional[str]
    prior_release_version: Optional[str]
    prior_content_digest: Optional[str]


@dataclass(frozen=True)
class WatchComparisonResult:
    outcome_kind: WatchOutcomeKind
    rule_id: str
    variant_key: str
    gene_symbol: str
    match_reason: str
    what_changed: str
    lab_classification: Optional[str]
    new_assertion_classification: Optional[str]
    prior_evidence_version: Optional[str]
    current_evidence_version: str
    current_content_digest: str
    patient_id: Optional[str]
    lab_finding_id: Optional[str]
    creates_review_item: bool
    assert_patient_impact: bool
    assertion: Optional[VariantAssertion]
    mapping_status: str


def _format_version(release: CuratedEvidenceRelease) -> str:
    return f"{release.source.source_id}@{release.source.release_version}"


def classify_assertion(
    *,
    policy: GenomicsComparisonPolicy,
    release: CuratedEvidenceRelease,
    assertion: VariantAssertion,
    lab: Optional[LabVariantInterpretation],
    context: ComparisonContext,
) -> WatchComparisonResult:
    mapping = resolved_patient_mapping(assertion.variant_key)
    version_label = _format_version(release)

    if mapping is None:
        kind = WatchOutcomeKind.AMBIGUOUS_MAPPING
        rule = policy.rule_for(kind)
        return WatchComparisonResult(
            outcome_kind=kind,
            rule_id=rule.rule_id,
            variant_key=assertion.variant_key,
            gene_symbol=assertion.gene_symbol,
            match_reason="variant appears in release without verified patient mapping",
            what_changed=f"curated assertion {assertion.classification} pending mapping review",
            lab_classification=lab.lab_classification if lab else None,
            new_assertion_classification=assertion.classification,
            prior_evidence_version=context.prior_release_version,
            current_evidence_version=version_label,
            current_content_digest=release.source.content_digest_sha256,
            patient_id=None,
            lab_finding_id=None,
            creates_review_item=rule.creates_review_item,
            assert_patient_impact=rule.assert_patient_impact,
            assertion=assertion,
            mapping_status="unresolved",
        )

    if assertion.withdrawn:
        kind = WatchOutcomeKind.SOURCE_WITHDRAWAL
        rule = policy.rule_for(kind)
        return WatchComparisonResult(
            outcome_kind=kind,
            rule_id=rule.rule_id,
            variant_key=assertion.variant_key,
            gene_symbol=assertion.gene_symbol,
            match_reason=f"verified mapping to patient {mapping.patient_id} and finding {mapping.lab_finding_id}",
            what_changed="curated source withdrew assertion for mapped variant",
            lab_classification=lab.lab_classification if lab else None,
            new_assertion_classification=assertion.classification,
            prior_evidence_version=context.prior_release_version,
            current_evidence_version=version_label,
            current_content_digest=release.source.content_digest_sha256,
            patient_id=mapping.patient_id,
            lab_finding_id=mapping.lab_finding_id,
            creates_review_item=rule.creates_review_item,
            assert_patient_impact=rule.assert_patient_impact,
            assertion=assertion,
            mapping_status="verified",
        )

    if assertion.conflicts_with_prior or (
        context.prior_curated_classification
        and context.prior_curated_classification != assertion.classification
        and assertion.classification
        in ("benign", "likely_benign")
        and context.prior_curated_classification in ("pathogenic", "likely_pathogenic")
    ):
        kind = WatchOutcomeKind.CONFLICTING_ASSERTION
        rule = policy.rule_for(kind)
        return WatchComparisonResult(
            outcome_kind=kind,
            rule_id=rule.rule_id,
            variant_key=assertion.variant_key,
            gene_symbol=assertion.gene_symbol,
            match_reason=f"verified mapping to patient {mapping.patient_id}",
            what_changed=(
                f"curated classification {context.prior_curated_classification} -> {assertion.classification} "
                "with conflict flag"
            ),
            lab_classification=lab.lab_classification if lab else None,
            new_assertion_classification=assertion.classification,
            prior_evidence_version=context.prior_release_version,
            current_evidence_version=version_label,
            current_content_digest=release.source.content_digest_sha256,
            patient_id=mapping.patient_id,
            lab_finding_id=mapping.lab_finding_id,
            creates_review_item=rule.creates_review_item,
            assert_patient_impact=rule.assert_patient_impact,
            assertion=assertion,
            mapping_status="verified",
        )

    lab_class = lab.lab_classification if lab else None
    curated_changed = (
        context.prior_curated_classification is not None
        and context.prior_curated_classification != assertion.classification
    )
    lab_differs = lab_class is not None and lab_class != assertion.classification

    curated_stable = (
        context.prior_curated_classification is not None
        and context.prior_curated_classification == assertion.classification
    )
    if curated_stable and (
        context.prior_release_version != version_label
        or context.prior_content_digest != release.source.content_digest_sha256
    ):
        kind = WatchOutcomeKind.UNCHANGED_REISSUE
        rule = policy.rule_for(kind)
        detail = "release metadata changed; curated assertion classification unchanged"
        if lab_differs:
            detail += " (lab interpretation preserved separately)"
        return WatchComparisonResult(
            outcome_kind=kind,
            rule_id=rule.rule_id,
            variant_key=assertion.variant_key,
            gene_symbol=assertion.gene_symbol,
            match_reason=f"verified mapping to patient {mapping.patient_id}",
            what_changed=detail,
            lab_classification=lab_class,
            new_assertion_classification=assertion.classification,
            prior_evidence_version=context.prior_release_version,
            current_evidence_version=version_label,
            current_content_digest=release.source.content_digest_sha256,
            patient_id=mapping.patient_id,
            lab_finding_id=mapping.lab_finding_id,
            creates_review_item=rule.creates_review_item,
            assert_patient_impact=rule.assert_patient_impact,
            assertion=assertion,
            mapping_status="verified",
        )

    if curated_changed or lab_differs:
        kind = WatchOutcomeKind.CLASSIFICATION_CHANGE
        rule = policy.rule_for(kind)
        parts: List[str] = []
        if lab_differs:
            parts.append(f"lab {lab_class} vs curated {assertion.classification}")
        if curated_changed:
            parts.append(
                f"prior curated {context.prior_curated_classification} -> {assertion.classification}"
            )
        return WatchComparisonResult(
            outcome_kind=kind,
            rule_id=rule.rule_id,
            variant_key=assertion.variant_key,
            gene_symbol=assertion.gene_symbol,
            match_reason=f"verified mapping to patient {mapping.patient_id} and finding {mapping.lab_finding_id}",
            what_changed="; ".join(parts) or "classification delta detected",
            lab_classification=lab_class,
            new_assertion_classification=assertion.classification,
            prior_evidence_version=context.prior_release_version,
            current_evidence_version=version_label,
            current_content_digest=release.source.content_digest_sha256,
            patient_id=mapping.patient_id,
            lab_finding_id=mapping.lab_finding_id,
            creates_review_item=rule.creates_review_item,
            assert_patient_impact=rule.assert_patient_impact,
            assertion=assertion,
            mapping_status="verified",
        )

    kind = WatchOutcomeKind.UNCHANGED_REISSUE
    rule = policy.rule_for(kind)
    return WatchComparisonResult(
        outcome_kind=kind,
        rule_id=rule.rule_id,
        variant_key=assertion.variant_key,
        gene_symbol=assertion.gene_symbol,
        match_reason=f"verified mapping to patient {mapping.patient_id}",
        what_changed="no effective classification change",
        lab_classification=lab_class,
        new_assertion_classification=assertion.classification,
        prior_evidence_version=context.prior_release_version,
        current_evidence_version=version_label,
        current_content_digest=release.source.content_digest_sha256,
        patient_id=mapping.patient_id,
        lab_finding_id=mapping.lab_finding_id,
        creates_review_item=rule.creates_review_item,
        assert_patient_impact=rule.assert_patient_impact,
        assertion=assertion,
        mapping_status="verified",
    )


def compare_release(
    *,
    policy: GenomicsComparisonPolicy,
    release: CuratedEvidenceRelease,
    lab_by_finding: Dict[str, LabVariantInterpretation],
    prior_state: Dict[str, ComparisonContext],
) -> List[WatchComparisonResult]:
    results: List[WatchComparisonResult] = []
    for assertion in release.assertions:
        mapping = resolved_patient_mapping(assertion.variant_key)
        lab: Optional[LabVariantInterpretation] = None
        if mapping and mapping.lab_finding_id:
            lab = lab_by_finding.get(mapping.lab_finding_id)
        ctx = prior_state.get(assertion.variant_key, ComparisonContext(None, None, None))
        results.append(
            classify_assertion(
                policy=policy,
                release=release,
                assertion=assertion,
                lab=lab,
                context=ctx,
            )
        )
    return results