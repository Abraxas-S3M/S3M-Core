# MEDX Medplum staging with Synthea (MX-24)

Synthetic interoperability rehearsal only — no PHI, no production credentials in git.

## Operator stack

```bash
docker compose -f docker-compose.medx-staging.yml up -d
export S3M_MEDX_MEDPLUM_BASE_URL=http://127.0.0.1:8103
export S3M_MEDX_MEDPLUM_CLIENT_ID=<client-id>
export S3M_MEDX_MEDPLUM_CLIENT_SECRET=<client-secret>
```

Create an OAuth client in the Medplum app UI, then load the fixed-seed cohort:

```bash
python scripts/medical/medx_synthea_generate_cohort.py
python scripts/medical/medx_synthea_load_medplum.py
```

Point MEDX at the live adapter:

```bash
export S3M_MEDX_FHIR_BACKEND=medplum_staging
```

Or set `backend: medplum_staging` in `configs/medical/medx_fhir_backend.yaml` (keep `fixtures` for CI).

## CI defaults

PR CI keeps `backend: fixtures`. Nightly job `.github/workflows/medx-medplum-staging-e2e.yml` boots the disposable stack when runners have Docker and optional repository secrets for OAuth.