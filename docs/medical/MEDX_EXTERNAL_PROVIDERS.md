# MEDX external model providers (Grok / xAI)

MEDX can route **synthetic-only** demo workloads to approved external APIs through `src/medical/model_gateway/`. No real-patient data may leave the boundary until contractual and technical prerequisites are satisfied.

## Architecture

- All outbound vendor HTTP uses `EgressClient` (`src/medical/model_gateway/egress.py`).
- Only hosts listed under `egress_allowed_hosts` in `configs/medical/medx_model_gateway.yaml` are permitted.
- Request bodies are omitted from error logs; each attempt records `destination_host` in the egress audit JSONL (default `data/medical/model_gateway_egress_audit.jsonl`).
- Provider policy (`allowed_data_classes`, `baa_executed`, `zero_data_retention`) is evaluated **before** any HTTP call.

## Enable Grok for a synthetic demo tenant

1. Set API key in the environment (never commit): `MEDX_XAI_API_KEY`.
2. Edit `configs/medical/medx_model_gateway.yaml` (or a tenant-specific copy referenced by `S3M_MEDX_MODEL_GATEWAY_CONFIG`):
   - Set `providers[].id: xai` → `enabled: true`.
   - Enable the desired model row (`grok-4.3` default, `grok-4.7` escalation) with `enabled: true`.
   - Confirm `policy.allowed_data_classes` includes only `SYNTHETIC` for demos.
3. Ensure `egress_allowed_hosts` includes the `base_url` host (`api.x.ai`, or the US regional host if you change `base_url` and pricing rows).
4. Call the gateway from synthetic workflows only, passing `data_class=SYNTHETIC`:

```python
from src.medical.model_gateway import MedxDataClass, ModelGateway
from src.medical.model_gateway.types import ChatMessage, ProviderCompletionRequest

gw = ModelGateway()
result = gw.complete(
    ProviderCompletionRequest(
        provider_id="xai",
        model="grok-4.3",
        messages=[ChatMessage("user", "SYNTHETIC chart summary for demo")],
        data_class=MedxDataClass.SYNTHETIC,
        tenant_id="tenant-synthetic-demo",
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
- Tests: `tests/medical/model_gateway/`