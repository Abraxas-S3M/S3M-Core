"""MG-01: follow-up findings must cite verbatim sentences present in source report text."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

from src.medical.model_gateway.tasks import FollowUpExtractionOutput, ImagingFinding


@dataclass(frozen=True)
class CitationCheckResult:
    passed: bool
    invalid_findings: int
    reasons: Tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "invalid_findings": self.invalid_findings,
            "reasons": list(self.reasons),
        }


def finding_citation_valid(report_text: str, finding: ImagingFinding) -> bool:
    sentence = finding.source_sentence
    if not sentence or not sentence.strip():
        return False
    if sentence not in report_text:
        return False
    start = finding.source_char_span[0] if len(finding.source_char_span) >= 2 else -1
    end = finding.source_char_span[1] if len(finding.source_char_span) >= 2 else -1
    if start < 0 or end <= start or end > len(report_text):
        return False
    if report_text[start:end] != sentence:
        return False
    return True


def apply_mg01_citation_gate(report_text: str, output: FollowUpExtractionOutput) -> FollowUpExtractionOutput:
    """Fail closed: any invalid citation forces abstain with MG-01 reason."""
    if output.abstain or not output.findings:
        return output

    invalid = [f for f in output.findings if not finding_citation_valid(report_text, f)]
    if not invalid:
        output.citation_check_passed = True
        return output

    output.abstain = True
    output.abstain_reason = "MG-01_citation_invalid"
    output.citation_check_passed = False
    return output


def citation_validity_rate(report_text: str, output: FollowUpExtractionOutput) -> float:
    if not output.findings:
        return 1.0
    ok = sum(1 for f in output.findings if finding_citation_valid(report_text, f))
    return ok / len(output.findings)


def count_hallucinated_findings(report_text: str, output: FollowUpExtractionOutput) -> int:
    """Findings whose source_sentence is absent from input (pre-abstention audit)."""
    return sum(1 for f in output.findings if f.source_sentence and f.source_sentence not in report_text)