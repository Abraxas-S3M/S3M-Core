# MEDX external model providers (Grok / xAI)

MEDX can route **synthetic-only** demo workloads to approved external APIs through `src/medical/model_gateway/`. No real-patient data may leave the boundary until contractual and technical prerequisites are satisfied.

## Architecture

- All outbound vendor HTTP uses `EgressClient` (`src/medical/model_gateway/egress.py`) with hosts from `egress_allowed_hosts` in the same YAML file.
- The unified broker is `MedxModelGateway` (`src/medical/model_gateway/gateway.py`).
- Only hosts listed under `egress_allowed_hosts` in `configs/medical/medx_model_gateway.yaml` are permitted.
- Request bodies are omitted from error logs; each attempt records `destination_host` in the egress audit JSONL (default `data/medical/model_gateway_egress_audit.jsonl`).
- Provider policy (`allowed_data_classes`, `baa_executed`, `zero_data_retention`) is evaluated **before** any HTTP call.

## Enable Grok for a synthetic demo tenant

1. Set API key in the environment (never commit): `MEDX_XAI_API_KEY`.
2. Edit `configs/medical/medx_model_gateway.yaml` (or a tenant-specific copy referenced by `S3M_MEDX_MODEL_GATEWAY_CONFIG`):
   - Set `providers.external.xai.grok.enabled: true`.
   - Add a tenant under `tenants` with `allowed_providers: [external.xai.grok]` for the synthetic demo tenant.
   - Confirm `allowed_data_classes` for xAI includes only `SYNTHETIC` for demos.
   - Use `default_model: grok-4.3` or invoke with escalation model `grok-4.7` when registered on the provider.
3. Ensure `egress_allowed_hosts` includes the `base_url` host (`api.x.ai`, or the US regional host if you change `base_url` and pricing rows).
4. Call the gateway from synthetic workflows only, passing `data_class=SYNTHETIC`:

```python
from src.medical.model_gateway import DataClassification, GatewayMessage, GatewayRequest, MedxModelGateway
from src.medical.model_gateway.egress import EgressClient
from src.medical.model_gateway.policy import load_egress_policy
from src.medical.model_gateway.providers.xai import XaiProvider

policy = load_egress_policy()
egress = EgressClient(policy.egress_allowed_hosts)
gw = MedxModelGateway(policy=policy)
gw.register_provider(XaiProvider(provider_cfg=policy.providers["external.xai.grok"], egress=egress))
result = gw.invoke(
    GatewayRequest(
        request_id="demo-1",
        tenant_id="tenant-synth-demo",
        task_id="draft",
        purpose="synthetic_demo",
        data_classification=DataClassification.SYNTHETIC,
        messages=[GatewayMessage(role="user", content="SYNTHETIC chart summary for demo")],
    )
)
```

5. Verify audit lines show `destination_host` and `data_class: SYNTHETIC` with no prompt content.

xAI server-side tools (web / X search) are not sent by `XaiProvider` — clinical drafts must not ingest unvetted live web content.

## Contractual prerequisites before real-patient use

Do **not** send PHI to xAI until all of the following are true:

| Requirement | YAML / ops signal |
|-------------|-------------------|
| Business Associate Agreement (BAA) executed with xAI | `policy.baa_executed: true` |
| Zero-data-retention (ZDR) API / enterprise terms in use | `policy.zero_data_retention: true` |
| `PHI` explicitly allowed for the tenant | add `PHI` to `allowed_data_classes` only after legal sign-off |
| Data residency / regional endpoint | set `base_url` to the approved regional endpoint and update model `prices_verified_on` and per-million pricing |
| Operator hazard analysis | document in hospital acceptance / site policy release |

The policy engine denies PHI when `baa_executed` or `zero_data_retention` is false, matching xAI enterprise HIPAA constraints.

## Cost notes

- Per-model pricing lives in YAML with `prices_verified_on`.
- Prompts with `prompt_tokens >= 200_000` apply `long_context_input_multiplier` (default `2.0`) to input cost in `ModelPriceConfig.estimate_cost_usd`.

## Related configuration

- Default catalog: `configs/medical/medx_model_gateway.yaml`
- Secrets: `MEDX_XAI_API_KEY` via `MedxSecretProvider` (never logged)
- Tests: `tests/medical/model_gateway/test_xai_external_provider.py`