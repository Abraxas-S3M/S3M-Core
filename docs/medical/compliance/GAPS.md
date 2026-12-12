# MEDX compliance gaps (MX-46)

DRAFT — tracks controls marked `partial`, `planned`, or `organizational` in
`configs/medical/compliance_controls.yaml`, plus operator-only obligations.

_Generated: 2026-12-12 10:39 UTC_

## Register gaps

| Control ID | Status | Framework | Owner | Title |
| --- | --- | --- | --- | --- |
| EU-AI-ACT-MONITORING | planned | EU AI Act | medx_ai_governance | Post-market monitoring — model monitoring module (MX-45) |
| EU-AI-ACT-RISK-MGMT | partial | EU AI Act | medx_ai_governance | Risk management for clinical AI assist (model gateway gate) |
| FDA-524B-SBOM | partial | FDA 524B | medx_engineering | Software bill of materials for MEDX upstream components |
| FDA-CDS-INTENDED-USE | partial | FDA CDS criteria | medx_regulatory | Non-device CDS boundary documentation (MX-37 follow-up) |
| HIPAA-164-312-a-2-i | partial | HIPAA Security Rule | medx_security | Access control — unique user identification (synthetic IdP rehearsal) |
| HIPAA-164-312-a-2-ii | organizational | HIPAA Security Rule | medx_clinical | Emergency access procedure (break-glass) — operator runbook |
| HIPAA-164-312-d | partial | HIPAA Security Rule | medx_security | Person or entity authentication — gateway credential hygiene |
| IEC-62304-SDLC | planned | IEC 62304 | medx_quality | Software lifecycle — design controls package (MX-38) |
| ISO-14971-RISK | partial | ISO 14971 | medx_quality | Hazard analysis — threat model and draft risk register |
| MX-36-MED-REC-KNOWLEDGE | partial | MEDX internal | medx_clinical | Offline medication knowledge seam (MX-36) |
| MX-40-FIPS-CRYPTO | planned | MEDX internal | medx_crypto | FIPS-ready crypto backends (MX-40) |
| MX-42-RESIDENCY | planned | MEDX internal | medx_edge | Deployment profiles and residency guard (MX-42) |
| MX-44-DATA-LIFECYCLE | planned | MEDX internal | medx_privacy | Retention engine and legal hold (MX-44) |
| MX-45-MODEL-CHANGE-CONTROL | partial | MEDX internal | medx_ai_governance | Locked model registry and change control (MX-45) |
| NCA-ECC-AUDIT | partial | NCA ECC/CCC | medx_security | Security monitoring and audit logging hooks |
| NIST-800-53-AC-2 | partial | NIST 800-53/171 | medx_quality | Account management — intended-use registry ownership |
| NIST-800-53-CM-2 | partial | NIST 800-53/171 | medx_quality | Baseline configuration — MEDX module intended-use coverage |
| NIST-800-53-CP-9 | planned | NIST 800-53/171 | medx_operations | System backup — encrypted backup drill (MX-44) |
| NIST-800-53-IA-2 | planned | NIST 800-53/171 | medx_security | Identification and authentication — enterprise IdP integration (MX-41) |
| NIST-800-53-IR-4 | planned | NIST 800-53/171 | medx_security | Incident handling — security events module (MX-43) |
| NIST-800-53-RA-3 | partial | NIST 800-53/171 | medx_security | Risk assessment — engineering risk register (draft) |
| NIST-800-53-SI-2 | partial | NIST 800-53/171 | medx_engineering | Flaw remediation — upstream SBOM catalog (MX-39 follow-up for vuln gates) |
| SECTION-508-WCAG22AA | partial | Section 508 | medx_ux | WCAG 2.2 AA automated checks on bilingual demo pages |

## Human / organizational obligations

| ID | Status | Owner | Title | Notes |
| --- | --- | --- | --- | --- |
| ORG-SOC2-TYPE-II | organizational | medx_quality | SOC 2 Type II independent audit | Engage auditor after engineering evidence packs stabilize; not automatable in-repo. |
| ORG-HITRUST-CERT | organizational | medx_security | HITRUST CSF validated assessment | Requires validated assessor and production control environment. |
| ORG-PENTEST | organizational | medx_security | Independent penetration test | Third-party test against deployed tenant profile; findings tracked outside public repo. |
| ORG-ISO-13485 | organizational | medx_quality | ISO 13485 quality management procedures | QMS SOPs, management review, and supplier controls live in operator QMS, not S3M-Core. |
| ORG-FDA-PRESUB | organizational | medx_regulatory | FDA pre-submission / SFDA consultation | Regulatory strategy and meeting minutes are confidential operator artifacts. |
| ORG-DHA-ATO | organizational | medx_gov | DHA ATO sponsor and assessor engagement | RMF package requires government sponsor; SSP placeholders exported via OSCAL tooling. |
| ORG-BAA-DPA | organizational | medx_privacy | BAAs and cross-border data-transfer contracts | Executed agreements with vendors and subprocessors; gateway encodes ZDR/BAA flags only. |
| ORG-PRIVATE-REPO | organizational | medx_engineering | Production deployment from private repository | S3M-Core remains public synthetic engineering; hospital production builds use private fork. |
