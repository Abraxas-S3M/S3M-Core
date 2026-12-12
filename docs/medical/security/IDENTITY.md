# MEDX enterprise identity (MX-41)

Hospital and DHA deployments replace demo JWT and fixture headers with federated identity, smart-card authentication, enforced MFA, and audited break-glass. Grants are always derived on the server from `configs/medical/identity.yaml` role mappings, lifecycle stores, or active break-glass records — never from request bodies.

## Customer types

| Deployment | Primary path | Notes |
|------------|--------------|-------|
| US DHA / federal | CAC/PIV via reverse proxy (`x509` in `identity.yaml`) | TLS terminates at the proxy; MEDX reads the client certificate from a configured header only when the client IP is in `trusted_proxy_cidrs`. |
| Commercial hospital (OIDC) | Entra ID, Okta, or Keycloak (`oidc` section) | Authorization code + PKCE; tokens stay server-side in SQLite sessions; browser receives an HttpOnly session cookie only. |
| Legacy SAML IdP | `saml` section | Optional `python3-saml` for full validation; minimal attribute parsing for engineering fixtures. |
| Provisioning | SCIM 2.0 `/api/medical/identity/scim/v2/Users` and `/Groups` | Bearer token from `S3M_MEDX_SCIM_BEARER_TOKEN`; synthetic tenants only in-repo. |

## Environment variables

| Variable | Purpose |
|----------|---------|
| `S3M_MEDX_OIDC_CLIENT_SECRET` | OIDC client secret (never committed) |
| `S3M_MEDX_SCIM_BEARER_TOKEN` | SCIM provisioning bearer token |
| `S3M_MEDX_IDENTITY_DB` | Override path for identity SQLite store |
| `S3M_MEDX_IDENTITY_POLICY` | Override path for `identity.yaml` |
| `app.state.medx_fixture_auth` | Set on the isolated demo app (`create_medx_demo_app`); do not enable on production |

## Session policy

Defaults in `configs/medical/identity.yaml`: 15 minute idle timeout, 12 hour absolute session, `Secure` + `SameSite` cookies. Logout clears the server session via `POST /api/medical/identity/logout`.

## MFA

Capabilities listed under `mfa_required_capabilities` require `amr`/`acr` evidence from the IdP, unless authentication used CAC/PIV (`x509_cac_piv`). Legacy GUI JWT scope files and demo fixture actors remain exempt until SSO cutover is complete.

## Break-glass

`POST /api/medical/identity/break-glass` with `patient_id` and `reason` grants time-boxed patient access (default 60 minutes), emits a high-severity audit event, notifies the privacy officer, and enqueues post-hoc review (`GET /api/medical/identity/access-review/break-glass-queue`).

## Routers without unified principal (MX-44 follow-up)

These `/api/medical/*` route modules do not yet depend on `get_medx_principal()` / `get_medx_workflow_principal`:

- `medical_cds_hooks_routes.py`
- `medical_crypto_routes.py`
- `medical_federated_research_routes.py`
- `medical_forecast_routes.py`
- `medical_hospital_launch_routes.py`
- `medical_i18n_routes.py`
- `medical_research_lab_routes.py`
- `medical_research_routes.py`
- `medical_telehealth_routes.py`

## Operator checklist

1. Copy `configs/medical/identity.yaml` per site; map IdP groups under `role_mappings`.
2. Install site CA bundle at the path configured in `x509.ca_bundle_path`.
3. Enable exactly one primary federation (`oidc` or `saml`) plus optional `x509` for smart cards.
4. Verify production server rejects `X-Medx-Fixture-*` headers (403).
5. Run `pytest tests/medical/identity/test_identity_mx41_smoke.py`.