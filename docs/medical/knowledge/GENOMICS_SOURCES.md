# Genomics and pharmacogenomics knowledge sources (MX-49)

All runtime HTTP uses `src/medical/knowledge/egress.py`. Synthetic fixtures live under
`fixtures/medical/knowledge/<source_id>/`. Operator bulk downloads use
`scripts/medical/knowledge_bulk/` → `data/medical/knowledge_bulk/` (gitignored).

| source_id | tier | commercial_use | licence | attribution | rate / limits |
|-----------|------|----------------|---------|-------------|----------------|
| clinvar | T2 | allowed | NCBI entrez terms of use | NCBI ClinVar | NCBI 3 r/s (10 with API key) |
| clingen | T2 | allowed | ClinGen data sharing policy | ClinGen / Allele Registry | 2 r/s (config default) |
| civic | T2 | allowed | CC0 1.0 | CIViC | 2 r/s |
| ensembl_vep | T2 | allowed | Apache 2.0 (Ensembl code); data per Ensembl docs | Ensembl / EMBL-EBI | 3 r/s |
| cpic | T2 | allowed | CPIC public guidelines | CPIC | 2 r/s |
| gnomad | T4 | requires_licence | gnomAD Terms of Use | Broad Institute gnomAD | 2 r/s; requires `licence_cleared` |
| open_targets | T4 | allowed | CC0 1.0 | Open Targets | 3 r/s |
| gwas_catalog | T4 | requires_licence | EBI terms of use | NHGRI-EBI GWAS Catalog (research context) | 3 r/s; `licence_cleared` |
| pgs_catalog | T4 | requires_licence | PGS Catalog terms | PGS Catalog (research context) | 3 r/s; `licence_cleared` |

## Usage notes

- Variant queries must include reference assembly: `build:GRCh38|<variant query>` (mismatch raises before lookup).
- GWAS Catalog and PGS Catalog are **research context only** — MEDX must not emit patient-level polygenic risk claims.
- gnomAD, GWAS, and PGS fragments ship with `licence_cleared: true` only for public synthetic engineering; production operators must record their own clearance reference in `configs/medical/knowledge_sources.d/`.
- API keys (NCBI, etc.) come from environment variables named in each fragment — never from the repository.