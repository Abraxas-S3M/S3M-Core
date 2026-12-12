# Integrative, botanical and Ayurvedic knowledge sources (MX-50)

Tiered open data for the integrative engine (MX-19). **Traditional-use tiers (T5) are not clinical evidence.**
All runtime copy remains **DRAFT — clinician review required**.

## Prerequisite note (MX-47)

Platform knowledge connector plugins (`configs/medical/knowledge_sources.d/`,
`src/medical/knowledge/plugins.py`, `tests/medical/knowledge_live/`) are **not merged on `main` yet**.
MX-50 ships an integrative-local store (`src/medical/integrative/knowledge/`) fed by synthetic fixture
slices and operator bulk ingests. When MX-47 lands, move HTTP connectors and YAML fragments to the
platform registry without changing tier semantics.

## Tier scheme (MX-47 aligned)

| Tier | Meaning | Example sources |
|------|---------|-----------------|
| T1 | Regulatory opinion | EMA HMPC herbal monographs |
| T2 | Authoritative reference monographs | NIH ODS fact sheets, NCCIH Herbs at a Glance |
| T3 | Literature indexes | Europe PMC, DHARA (link-out only) |
| T4 | Chemistry / mechanism plausibility | Dr. Duke activities, COCONUT, LOTUS, IMPPAT (when licensed) |
| T5 | Ethnobotanical / traditional use | Dr. Duke ethnobotany, IMPPAT traditional rows (when licensed) |

R3 caps **traditional-use-only** routes at score **25** (`TRADITIONAL_ONLY_CEILING`).

## Sources

### Dr. Duke's Phytochemical and Ethnobotanical Databases (USDA ARS)

- **Tiers:** T4 (chemistry/activities), T5 (ethnobotanical uses)
- **Licence:** CC0 1.0
- **Commercial use:** allowed
- **Attribution:** U.S. Department of Agriculture, Agricultural Research Service
- **Ingest:** `scripts/medical/knowledge_bulk/ingest_duke_phytochemical.py` → `data/medical/knowledge_bulk/`

### COCONUT 2.0

- **Tier:** T4
- **Licence:** CC0 1.0
- **Commercial use:** allowed
- **Attribution:** COCONUT 2.0 — natural products database
- **Runtime:** REST (pending MX-47 egress); tests use `fixtures/medical/integrative_knowledge/coconut/`

### LOTUS (Wikidata SPARQL)

- **Tier:** T4
- **Licence:** CC0 1.0
- **Commercial use:** allowed
- **Attribution:** LOTUS initiative; Wikidata contributors

### NIH ODS fact sheets API

- **Tier:** T2
- **Licence:** Public domain (US Government)
- **Attribution:** NIH Office of Dietary Supplements

### NCCIH Herbs at a Glance

- **Tier:** T2
- **Licence:** Public domain (US Government)
- **Attribution:** NCCIH
- **Ingest:** `scripts/medical/knowledge_bulk/ingest_nccih_herbs.py`

### EMA HMPC EU herbal monographs

- **Tier:** T1
- **Licence:** EMA website reuse — reproduction authorised provided the source is acknowledged (© European Medicines Agency)
- **Commercial use:** allowed with attribution
- **Attribution:** European Medicines Agency (EMA)
- **Ingest:** `scripts/medical/knowledge_bulk/ingest_ema_hmpc.py`

### Europe PMC REST API

- **Tier:** T3
- **Licence:** Europe PMC terms; article-level licences apply
- **Commercial use:** unknown — verify per article before redistribution

### IMPPAT 2.0

- **Tiers:** T4 / T5
- **Licence:** No clear commercial licence published
- **Commercial use:** requires_licence — **disabled** until `licence_cleared: true` with written permission

### DHARA (Ayurveda research index)

- **Tier:** T3
- **Licence:** Educational / non-commercial — **link-out only**, no ingestion
- **URL pattern:** `https://dharaonline.org/search?query=…`

### Natural Medicines (subscription)

- **Tier:** T2
- **Licence:** Commercial subscription
- **Status:** adapter + fake fixture only; disabled until contract and `licence_cleared`

## Honest gap — Ayurveda clinical evidence

There is **no open, commercially licensed Ayurveda clinical outcomes database** suitable for automated
evidence grading. Structured clinical knowledge requires partnership (e.g. IMPPAT authors, CCRAS,
AVP Research Foundation) — a business and licensing decision, not an engineering workaround.

## Mechanism hints (interaction engine)

`PhytochemicalMechanismEnrichment` reports tier-T4 enzyme/transporter activities as
**mechanism plausibility — not a confirmed interaction** (`severity=info` only; never a safety gate).