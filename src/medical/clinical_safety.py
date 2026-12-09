"""Clinical safety guards — fail closed on treatment-order language in AI outputs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Sequence

# Patterns that imply autonomous care actions; block in Phase 1 advisory outputs.
_TREATMENT_ORDER_PATTERNS: Sequence[re.Pattern[str]] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(prescribe|order|administer|dispense)\s+(?:patient|the\s+patient)",
        r"\b(increase|decrease|adjust)\s+(?:dose|dosage)\b",
        r"\bstart\s+(?:patient\s+on|treatment\s+with)\b",
        r"\bdiscontinue\s+(?:medication|therapy)\b",
        r"\bimmediate\s+treatment\s+required\b",
    )
)


@dataclass
class SafetyVerdict:
    allowed: bool
    human_review_required: bool = True
    violations: List[str] = field(default_factory=list)
    provenance_required: bool = True

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "human_review_required": self.human_review_required,
            "violations": list(self.violations),
            "provenance_required": self.provenance_required,
        }


def scan_for_treatment_orders(text: str) -> List[str]:
    violations: List[str] = []
    for pattern in _TREATMENT_ORDER_PATTERNS:
        if pattern.search(text or ""):
            violations.append(f"treatment_order_language:{pattern.pattern}")
    return violations


def evaluate_clinical_output(text: str) -> SafetyVerdict:
    violations = scan_for_treatment_orders(text)
    return SafetyVerdict(
        allowed=len(violations) == 0,
        human_review_required=True,
        violations=violations,
        provenance_required=True,
    )


def assert_role_allowed(role: str, allowed_roles: Sequence[str]) -> bool:
  # Hospital RBAC: unknown or denied roles must not receive clinical bundles.
    normalized = (role or "").strip().lower()
    if not normalized:
        return False
    return normalized in {r.strip().lower() for r in allowed_roles}