# MEDX terminology services (MX-48)

Unified vocabulary access for engines and operators: symptoms → HPO, diagnoses → ICD-11
(and ICD-10-CM crosswalk), labs → LOINC, drugs → RxNorm (via existing knowledge connector),
literature topics → MeSH, plus UMLS when a deployment records UMLS licence clearance.

## Code systems

| System | FHIR URI | Knowledge fragment | Credentials |
|--------|----------|-------------------|-------------|
| MeSH | `http://id.nlm.nih.gov/mesh` | `configs/medical/knowledge_sources.d/mesh.yaml` | None |
| ICD-11 | `http://id.who.int/icd/entity` | `icd11.yaml` | `ICD_API_CLIENT_ID`, `ICD_API_CLIENT_SECRET` |
| ICD-10-CM | `http://hl7.org/fhir/sid/icd-10-cm` | Crosswalk fixtures | Deployment ICD-10 licence |
| LOINC | `http://loinc.org` | `loinc.yaml` | `LOINC_USERNAME`, `LOINC_PASSWORD` + `licence_cleared` |
| UMLS | `http://www.nlm.nih.gov/research/umls` | `umls.yaml` | `UMLS_API_KEY` + UMLS agreement |
| HPO | `http://purl.obolibrary.org/obo/hp` | `hpo.yaml` | None (Clinical Tables) |
| RxNorm | `http://www.nlm.nih.gov/research/umls/rxnorm` | `medx_knowledge_sources.yaml` (`rxnorm`) | None |

## Licences (verify on source sites before production)

- **MeSH / RxNorm / Clinical Tables HPO**: NLM [Terms and Conditions](https://www.nlm.nih.gov/databases/download/terms_and_conditions.html) — attribute NLM.
- **ICD-11**: Register at [WHO ICD API](https://icd.who.int/icdapi) and accept WHO terms. Air-gapped sites may point `base_url` at a locally deployed ICD-API container.
- **LOINC**: Regenstrief LOINC licence — set `licence_cleared: true` in `configs/medical/terminology_deployment.yaml` after acceptance.
- **UMLS**: Sign the [UMLS licence](https://www.nlm.nih.gov/databases/umls.html); enable with `licence_cleared.umls: true`. SNOMED CT routes require `snomed_licensed: true` per affiliate rules.

## API

- `POST /api/medical/terminology/$lookup` — FHIR Parameters in/out
- `POST /api/medical/terminology/$translate`
- `GET /api/medical/terminology/search?system=&filter=`
- `GET /api/medical/terminology/status` — offline staleness

Clinician (`medx:review`) or operator (`medx:policy_admin`) principals only.

## Offline packs

Operators download bulk releases via `scripts/medical/knowledge_bulk/` (SHA-256 manifest under
`data/medical/knowledge_bulk/`, gitignored). CI uses synthetic slices under `fixtures/medical/terminology/`.

Live HTTP requires `S3M_MEDX_KNOWLEDGE_LIVE=1` and credentials where noted.

## MX-47 prerequisite

Fragment YAML lives in `configs/medical/knowledge_sources.d/`. When **MX-47** merges (`plugins.py`,
central registry), terminology connectors register with `@register_connector` and HTTP merges into
the platform knowledge layer. Until then, `TerminologyService` loads fragments locally (fixture mode).