"""MX-49 genomics and pharmacogenomics knowledge connectors (plugin registry)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import quote

from src.medical.knowledge.config import KnowledgePlatformConfig, KnowledgeSourceConfig, ncbi_request_params
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.genomics_query import BuildScopedQuery, assert_build_matches, parse_build_scoped_query
from src.medical.knowledge.plugins import register_connector


def _record(
    *,
    source_id: str,
    record_id: str,
    title: str,
    url: str,
    licence: str,
    payload: Dict[str, Any],
    source_version: str = "",
    attribution: Optional[str] = None,
) -> KnowledgeRecord:
    if attribution:
        payload = {**payload, "attribution": attribution}
    return KnowledgeRecord(
        source_id=source_id,
        record_id=record_id,
        title=title,
        url=url,
        retrieved_at=utc_now_iso(),
        source_version=source_version or source_id,
        licence=licence,
        payload=payload,
    )


def _scoped_variant_query(query: str, *, default_build: str) -> BuildScopedQuery:
    if query.startswith("record_id:"):
        return BuildScopedQuery(genome_build=default_build, body=query)
    return parse_build_scoped_query(query, default_build=default_build)


@register_connector("clinvar")
class ClinVarConnector(BaseKnowledgeConnector):
    """ClinVar release summaries via NCBI E-utilities (rate limits from platform config)."""

    def __init__(
        self,
        *,
        cfg: KnowledgeSourceConfig,
        platform: KnowledgePlatformConfig,
        egress: KnowledgeEgressClient,
    ) -> None:
        self._cfg = cfg
        self._platform = platform
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "NCBI ClinVar"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        scoped = _scoped_variant_query(query, default_build=self._cfg.default_genome_build)
        assert_build_matches(scoped, self._cfg.default_genome_build)
        body = scoped.body
        if body.startswith("record_id:"):
            rcv = body.split(":", 1)[1].strip()
            params = {
                "db": "clinvar",
                "id": rcv,
                "retmode": "json",
                **ncbi_request_params(self._platform),
            }
            doc = self._egress.get_json(f"{self._cfg.base_url}esummary.fcgi", params=params)
        else:
            term = body.removeprefix("variant:").removeprefix("gene:").strip()
            params = {
                "db": "clinvar",
                "term": term,
                "retmax": "5",
                "retmode": "json",
                **ncbi_request_params(self._platform),
            }
            search = self._egress.get_json(f"{self._cfg.base_url}esearch.fcgi", params=params)
            ids = list((search.get("esearchresult") or {}).get("idlist") or [])
            if not ids:
                return []
            params = {
                "db": "clinvar",
                "id": ",".join(ids[:5]),
                "retmode": "json",
                **ncbi_request_params(self._platform),
            }
            doc = self._egress.get_json(f"{self._cfg.base_url}esummary.fcgi", params=params)

        result = (doc.get("result") or {}) if isinstance(doc, dict) else {}
        uids = [uid for uid in result.get("uids") or [] if uid != "uids"]
        out: List[KnowledgeRecord] = []
        for uid in uids[:5]:
            row = result.get(uid) or {}
            if not isinstance(row, dict):
                continue
            title = str(row.get("title") or row.get("description") or uid)
            clinical = str(row.get("clinical_significance") or row.get("clinical_significance_description") or "")
            record_id = str(row.get("accession") or uid)
            payload = {
                "genome_build": scoped.genome_build,
                "clinical_significance": clinical,
                "last_evaluated": row.get("last_evaluated"),
                "genes": row.get("genes"),
                "raw": row,
            }
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=record_id,
                    title=title,
                    url=f"https://www.ncbi.nlm.nih.gov/clinvar/{record_id}/",
                    licence=self.licence,
                    payload=payload,
                    source_version=str(row.get("version") or "clinvar"),
                    attribution=self._attribution,
                )
            )
        return out


@register_connector("gnomad")
class GnomADConnector(BaseKnowledgeConnector):
    """gnomAD population allele frequencies (GraphQL)."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "gnomAD"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        scoped = _scoped_variant_query(query, default_build=self._cfg.default_genome_build)
        assert_build_matches(scoped, self._cfg.default_genome_build)
        variant_id = scoped.body.removeprefix("record_id:").removeprefix("variant:").strip()
        gql = {
            "query": (
                "query($variantId: String!) { variantDetails(variantId: $variantId) "
                "{ variant_id genome build exome { ac an af } } }"
            ),
            "variables": {"variantId": variant_id},
        }
        doc = self._egress.post_json(self._cfg.base_url, json_body=gql)
        data = (doc.get("data") or {}).get("variantDetails") or doc.get("data") or doc
        if not data:
            return []
        rid = str(data.get("variant_id") or variant_id)
        payload = {"genome_build": scoped.genome_build, "variant": data}
        return [
            _record(
                source_id=self.source_id,
                record_id=rid,
                title=f"gnomAD {rid}",
                url=f"https://gnomad.broadinstitute.org/variant/{quote(rid)}",
                licence=self.licence,
                payload=payload,
                source_version=str(data.get("build") or scoped.genome_build),
                attribution=self._attribution,
            )
        ]


@register_connector("clingen")
class ClinGenConnector(BaseKnowledgeConnector):
    """ClinGen Allele Registry + gene validity curations."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "ClinGen"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        scoped = _scoped_variant_query(query, default_build=self._cfg.default_genome_build)
        assert_build_matches(scoped, self._cfg.default_genome_build)
        body = scoped.body
        out: List[KnowledgeRecord] = []
        if body.startswith("record_id:") or body.startswith("gene:"):
            gene = body.split(":", 1)[-1].strip()
            doc = self._egress.get_json(
                f"{self._cfg.base_url}validity/gene/search",
                params={"q": gene, "limit": 5},
            )
            rows = doc.get("results") or doc.get("data") or []
            if isinstance(rows, dict):
                rows = [rows]
            for row in rows[:5]:
                if not isinstance(row, dict):
                    continue
                rid = str(row.get("gene_symbol") or row.get("id") or gene)
                payload = {"genome_build": scoped.genome_build, "gene_validity": row}
                out.append(
                    _record(
                        source_id=self.source_id,
                        record_id=rid,
                        title=f"ClinGen validity {rid}",
                        url=f"https://clinicalgenome.org/genes/{quote(rid)}",
                        licence=self.licence,
                        payload=payload,
                        source_version=str(row.get("version") or "clingen"),
                        attribution=self._attribution,
                    )
                )
            return out

        allele = body.removeprefix("allele:").removeprefix("variant:").strip()
        doc = self._egress.get_json(
            f"{self._cfg.base_url}allele",
            params={"fields": "all", "include": "NCPI", "hgvs": allele},
        )
        ca_id = str(doc.get("ca_id") or doc.get("id") or allele)
        payload = {"genome_build": scoped.genome_build, "allele_registry": doc}
        return [
            _record(
                source_id=self.source_id,
                record_id=ca_id,
                title=f"ClinGen allele {ca_id}",
                url=f"https://reg.genome.network/allele/{quote(ca_id)}",
                licence=self.licence,
                payload=payload,
                source_version=str(doc.get("version") or "clingen"),
                attribution=self._attribution,
            )
        ]


@register_connector("civic")
class CivicConnector(BaseKnowledgeConnector):
    """CIViC clinical evidence summaries (cancer variants)."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "CIViC"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        scoped = _scoped_variant_query(query, default_build=self._cfg.default_genome_build)
        assert_build_matches(scoped, self._cfg.default_genome_build)
        term = scoped.body.removeprefix("record_id:").strip()
        gql = {
            "query": (
                "query($query: String!) { evidenceItems(searchTerms: $query) "
                "{ nodes { id description disease { name } therapies { name } significance evidenceLevel } } }"
            ),
            "variables": {"query": term},
        }
        doc = self._egress.post_json(self._cfg.base_url, json_body=gql)
        nodes = (
            (doc.get("data") or {}).get("evidenceItems", {}).get("nodes")
            or doc.get("evidenceItems")
            or []
        )
        out: List[KnowledgeRecord] = []
        for row in nodes[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("id") or term)
            title = str(row.get("description") or f"CIViC evidence {rid}")[:160]
            payload = {"genome_build": scoped.genome_build, "evidence": row}
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=title,
                    url=f"https://civicdb.org/evidence/{quote(rid)}/summary",
                    licence=self.licence,
                    payload=payload,
                    source_version="civic",
                    attribution=self._attribution,
                )
            )
        return out


@register_connector("ensembl_vep")
class EnsemblVepConnector(BaseKnowledgeConnector):
    """Ensembl REST variant consequence (GRCh38 default; build explicit in query)."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "Ensembl"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        scoped = _scoped_variant_query(query, default_build=self._cfg.default_genome_build)
        assert_build_matches(scoped, self._cfg.default_genome_build)
        hgvs = scoped.body.removeprefix("record_id:").removeprefix("variant:").strip()
        species = "homo_sapiens"
        doc = self._egress.get_json(
            f"{self._cfg.base_url}vep/{species}/hgvs/{quote(hgvs, safe='')}",
            params={"content-type": "application/json"},
        )
        rows = doc if isinstance(doc, list) else [doc]
        out: List[KnowledgeRecord] = []
        for row in rows[:3]:
            if not isinstance(row, dict):
                continue
            consequences = row.get("transcript_consequences") or []
            most = consequences[0] if consequences else {}
            rid = str(row.get("id") or hgvs)
            title = str(most.get("consequence_terms") or most.get("impact") or "VEP annotation")
            if isinstance(title, list):
                title = ",".join(str(t) for t in title)
            payload = {
                "genome_build": scoped.genome_build,
                "assembly_name": row.get("assembly_name"),
                "consequences": consequences,
            }
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=f"VEP {title}",
                    url="https://www.ensembl.org/",
                    licence=self.licence,
                    payload=payload,
                    source_version=str(row.get("assembly_name") or scoped.genome_build),
                    attribution=self._attribution,
                )
            )
        return out


@register_connector("cpic")
class CpicConnector(BaseKnowledgeConnector):
    """CPIC guideline API — complements ClinPGx for PGx prescribing drafts."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "CPIC"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        gene = query.removeprefix("record_id:").strip()
        doc = self._egress.get_json(f"{self._cfg.base_url}genes/{quote(gene)}")
        rows = doc if isinstance(doc, list) else [doc]
        out: List[KnowledgeRecord] = []
        for row in rows[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("symbol") or row.get("gene") or gene)
            payload = dict(row)
            payload["attribution"] = self._attribution
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=f"CPIC gene {rid}",
                    url=f"https://cpicpgx.org/genes/{quote(rid)}",
                    licence=self.licence,
                    payload=payload,
                    source_version=str(row.get("cpicVersion") or row.get("version") or "cpic"),
                    attribution=self._attribution,
                )
            )
        return out


@register_connector("open_targets")
class OpenTargetsConnector(BaseKnowledgeConnector):
    """Open Targets Platform target–disease evidence (CC0)."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "Open Targets"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        term = query.removeprefix("record_id:").strip()
        gql = {
            "query": (
                "query($q: String!) { search(queryString: $q) "
                "{ hits { id name entity } } }"
            ),
            "variables": {"q": term},
        }
        doc = self._egress.post_json(self._cfg.base_url, json_body=gql)
        hits = ((doc.get("data") or {}).get("search") or {}).get("hits") or doc.get("hits") or []
        out: List[KnowledgeRecord] = []
        for row in hits[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("id") or term)
            title = str(row.get("name") or rid)
            payload = {"hit": row}
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=title,
                    url="https://platform.opentargets.org/",
                    licence=self.licence,
                    payload=payload,
                    source_version="open_targets",
                    attribution=self._attribution,
                )
            )
        return out


@register_connector("gwas_catalog")
class GwasCatalogConnector(BaseKnowledgeConnector):
    """GWAS Catalog association context — research only, not patient risk claims."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "GWAS Catalog"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        scoped = _scoped_variant_query(query, default_build=self._cfg.default_genome_build)
        term = scoped.body.removeprefix("record_id:").strip()
        doc = self._egress.get_json(f"{self._cfg.base_url}studies/search/findByPubmedId", params={"pubmedId": term})
        embedded = doc.get("_embedded") or {}
        studies = embedded.get("studies") or doc.get("studies") or []
        out: List[KnowledgeRecord] = []
        for row in studies[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("accessionId") or row.get("id") or term)
            title = str(row.get("diseaseTrait") or f"GWAS study {rid}")
            payload = {
                "genome_build": scoped.genome_build,
                "research_context_only": True,
                "study": row,
            }
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=title,
                    url=f"https://www.ebi.ac.uk/gwas/studies/{quote(rid)}",
                    licence=self.licence,
                    payload=payload,
                    source_version="gwas_catalog",
                    attribution=self._attribution,
                )
            )
        if out:
            return out
        doc = self._egress.get_json(f"{self._cfg.base_url}efotraits/search/findByEfoId", params={"efoId": term})
        traits = (doc.get("_embedded") or {}).get("efoTraits") or []
        for row in traits[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("shortForm") or term)
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=str(row.get("trait") or rid),
                    url="https://www.ebi.ac.uk/gwas/",
                    licence=self.licence,
                    payload={"genome_build": scoped.genome_build, "research_context_only": True, "trait": row},
                    source_version="gwas_catalog",
                    attribution=self._attribution,
                )
            )
        return out


@register_connector("pgs_catalog")
class PgsCatalogConnector(BaseKnowledgeConnector):
    """PGS Catalog scores — research context only."""

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "PGS Catalog"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        term = query.removeprefix("record_id:").strip()
        doc = self._egress.get_json(f"{self._cfg.base_url}score/search", params={"term": term})
        results = doc.get("results") or []
        out: List[KnowledgeRecord] = []
        for row in results[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("id") or term)
            payload = {"research_context_only": True, "score": row}
            out.append(
                _record(
                    source_id=self.source_id,
                    record_id=rid,
                    title=str(row.get("name") or f"PGS {rid}"),
                    url=f"https://www.pgscatalog.org/score/{quote(rid)}",
                    licence=self.licence,
                    payload=payload,
                    source_version=str(row.get("published_date") or "pgs_catalog"),
                    attribution=self._attribution,
                )
            )
        return out
