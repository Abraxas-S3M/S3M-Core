# MEDX security telemetry (MX-43)

## Purpose

Give customer security teams tamper-evident, PHI-free security events suitable for SIEM ingestion, plus incident reporting clocks and HIPAA accounting of disclosures.

## Event pipeline

1. Platform modules call `emit_security_event` or integration helpers in `src/medical/security_events/integration.py`.
2. Events are stored in a hash-chained SQLite ledger under `data/medical/security_events/`.
3. The SIEM exporter formats each event as **CEF**, **RFC 5424 syslog JSON**, and **HTTPS OCSF JSON** (Splunk HEC, Elastic, Sentinel shapes).
4. Sequence numbers and `entry_hash` values let receivers detect gaps or tampering.

## PHI-free logging

`MedxPhiScrubFilter` scrubs synthetic-PHI patterns from MEDX loggers. Patient references in events are **tenant-scoped HMAC pseudonyms** (`S3M_MEDX_TELEMETRY_PEPPER` in production).

## Configuration

| File | Role |
|------|------|
| `configs/medical/security_siem_export.yaml` | SIEM sink profiles (until MX-42 `deployment_profiles` supplies site defaults) |
| `configs/medical/incident_regimes.yaml` | Regulator reporting clocks — all timers marked `confirm_with_counsel` |

Environment overrides:

- `S3M_MEDX_SECURITY_EVENTS_DB`
- `S3M_MEDX_SIEM_PROFILE`
- `S3M_MEDX_TELEMETRY_PEPPER`

## Prerequisites (follow-up)

- **MX-41** (`src/medical/identity/`): wire `on_identity_auth` for real OIDC/SAML/x509/MFA/break-glass flows.
- **MX-42** (`configs/medical/deployment_profiles/`): select SIEM profile and residency guard hooks per deployment.

## API

Router: `/api/medical/security_telemetry` (auto-mounted). Operator fixture: `site-policy-operator` with `medx:policy_admin`.

## Incident workflow

Open incidents manually or from security events. Clocks and tasks are derived from `incident_regimes.yaml`. Notifications use `schedule_notification` with template `incidents.reporting_clock_due`.

## Disclosure accounting

`POST /disclosures` records FHIR write-backs, payer packets, research releases, and exports. `GET /disclosures/report` returns a six-year patient window (HIPAA 164.528).