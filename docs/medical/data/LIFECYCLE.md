# MEDX data lifecycle (MX-44)

Synthetic MEDX pilots must know where patient data lives, how long it is kept, when purge is blocked, and how encrypted backups restore within documented targets.

## Inventory

- Registry: `configs/medical/data_inventory.yaml`
- Regenerate: `PYTHONPATH=. python scripts/medical/data_inventory_scan.py`
- CI check: `python scripts/medical/data_inventory_scan.py --check`

Each entry records path pattern, data classes (PHI, PII, genomic, SUD/Part 2, research, operational), tenant column, and retention rule id.

## Retention

- Rules: `configs/medical/retention_rules.yaml` (durations marked `confirm_with_counsel` need legal review before production)
- Engine: `src/medical/lifecycle/retention.py`
- Dry-run API: `POST /api/medical/lifecycle/retention/dry-run` (requires `medx:policy_admin`)
- Purge emits a deletion certificate hash on the platform audit chain.

## Legal hold

Holds apply by tenant with optional patient or case scope. Active holds skip purge candidates. All hold changes are audited.

## Erasure and restriction

GDPR/PDPL-style requests run through `ErasureWorkflowService`. Clinical retention and active legal hold restrict processing instead of deleting, with an explicit explanation in the audit trail.

## Backup and restore

Encrypted backups wrap `staging_release.backup` tar output with MX-40 crypto envelopes (`src/medical/lifecycle/backup.py`). Restore drills measure RPO/RTO against `configs/medical/lifecycle_restore_targets.yaml` until MX-42 deployment profiles supply live targets.

## Tenant isolation

- Static SQL audit: `src/medical/lifecycle/tenant_sql_audit.py`
- Runtime tests exercise tenant-scoped queries on shared SQLite stores.

## Export sensitivity

FHIR exports attach `meta.security` labels (HL7 confidentiality, 42CFRPart2, mental health, HIV) and Part 2 redisclosure text. Disclosure is gated by the consent engine before labels are applied.

## Prerequisites note

MX-41 (`src/medical/identity/`) and MX-42 (`configs/medical/deployment_profiles/`) are not on `main` in this wave; principal wiring on all patient-data routers and profile-native restore targets follow when those prompts merge.