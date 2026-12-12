# Adding a MEDX knowledge source (MX-47)

## 1. Config fragment (no shared-file edit required)

Add `configs/medical/knowledge_sources.d/<your_source>.yaml`:

```yaml
sources:
  my_source:
    display_name: My curated source
    tier: T2
    commercial_use: true
    licence_cleared: true
    licence: CC BY 4.0
    licence_ref: https://example.invalid/licence
    allowed_hosts:
      - api.example.invalid
    base_url: https://api.example.invalid/v1/
    cache_ttl_seconds: 86400
    rate_limit_per_second: 2
    record_id_kind: id
```

Duplicate `source_id` values across the main file and fragments fail at startup.

## 2. Connector plug-in

Create `src/medical/knowledge/connectors/my_source.py`:

```python
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso
from src.medical.knowledge.plugins import register_connector

@register_connector("my_source")
class MySourceConnector(BaseKnowledgeConnector):
    source_id = "my_source"

    def fetch(self, query: str) -> list[KnowledgeRecord]:
        ...
```

The `connectors` package auto-imports modules via `pkgutil`; no change to `registry.py`.

## 3. Fixtures and offline tests

- Record JSON/XML under `fixtures/medical/knowledge/my_source/`
- Extend `tests/medical/knowledge/fixture_transport.py` host routing
- Add connector coverage in `tests/medical/knowledge/`

## 4. Live contract check (nightly only)

Add `tests/medical/knowledge_live/test_my_source_live.py` marked `live_api` and `allow_network`.

## 5. Intended use and ledger

Update `docs/medical/intended_use/knowledge.yaml` when behaviour affects clinical modules.
Add a row to the wave ledger when shipping.