# Accessibility Conformance Report (ACR) — DRAFT

**Product:** Abraxas MEDX (synthetic engineering build in S3M-Core)  
**Standards:** U.S. Section 508 (2018 Refresh); WCAG 2.2 Level AA  
**Status:** DRAFT — clinician-facing pages require independent accessibility expert review.

_Generated: 2026-12-12 10:39 UTC_

## Evaluation methods

- Automated scans only (no manual keyboard, screen reader, or cognitive walkthrough).
- Offline `axe-core` (vendored gzip) executed in Playwright browser tests:
  - `tests/medical/browser/test_medx_i18n_accessibility.py::test_patient_demo_axe_zero_violations`
  - `tests/medical/browser/test_medx_i18n_accessibility.py::test_workflow_demo_rtl_snapshot`
- Tags exercised: `wcag2a`, `wcag2aa`, `wcag22aa`.

## Scope

| Page / surface | Locale | Result (automated) |
| --- | --- | --- |
| `/medx-patient-demo/` | en | Zero axe violations in CI rehearsal |
| `/medx-demo/` workflow shell | ar (RTL) | Zero axe violations; RTL layout smoke |

## Limitations (gaps)

- Demo static pages only — production EMR integrations and tenant branding not evaluated.
- Color contrast on operator-custom themes, PDF exports, and video telehealth UI not covered.
- No VPAT signature; complete VPAT/ACR requires vendor accessibility specialist.

## WCAG 2.2 conformance summary (draft)

| Level | Automated claim | Notes |
| --- | --- | --- |
| A | Supports (demo pages) | Based on passing axe rulesets only |
| AA | Supports (demo pages) | Expert review required for production |

## Remediation process

Violations block browser CI for covered pages. Fixes land in `src/medical/workflow/static/**`
only when another MEDX prompt owns those assets; log cross-team defects in compliance GAPS.
