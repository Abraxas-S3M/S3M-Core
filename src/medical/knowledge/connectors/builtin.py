"""NLM/NIH knowledge connector implementations — synthetic queries only."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from src.medical.knowledge.config import KnowledgePlatformConfig, KnowledgeSourceConfig, ncbi_request_params
from src.medical.knowledge.connector import BaseKnowledgeConnector, KnowledgeRecord, utc_now_iso
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.plugins import register_connector


def _first_text(elem: Optional[ET.Element], path: str) -> str:
    if elem is None:
        return ""
    found = elem.find(path)
    return (found.text or "").strip() if found is not None else ""


@register_connector("pubmed")
class PubMedConnector(BaseKnowledgeConnector):
    source_id = "pubmed"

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

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.strip()
        if q.startswith("record_id:"):
            pmid = q.split(":", 1)[1].strip()
            return self._fetch_single(pmid)
        params = {"db": "pubmed", "term": q, "retmax": "5", "retmode": "json", **ncbi_request_params(self._platform)}
        search_url = f"{self._cfg.base_url}esearch.fcgi"
        search_doc = self._egress.get_json(search_url, params=params)
        ids = list((search_doc.get("esearchresult") or {}).get("idlist") or [])
        out: List[KnowledgeRecord] = []
        for pmid in ids[:5]:
            out.extend(self._fetch_single(str(pmid)))
        return out

    def _fetch_single(self, pmid: str) -> List[KnowledgeRecord]:
        params = {
            "db": "pubmed",
            "id": pmid,
            "retmode": "xml",
            **ncbi_request_params(self._platform),
        }
        xml_text = self._egress.get_text(f"{self._cfg.base_url}efetch.fcgi", params=params)
        root = ET.fromstring(xml_text)
        article = root.find(".//PubmedArticle")
        if article is None:
            return []
        title = _first_text(article, ".//ArticleTitle")
        version = _first_text(article, ".//PubMedPubDate/Year") or "unknown"
        payload = {"pmid": pmid, "title": title, "raw_xml_excerpt": xml_text[:512]}
        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=pmid,
                title=title or f"PubMed {pmid}",
                url=url,
                retrieved_at=utc_now_iso(),
                source_version=version,
                licence=self.licence,
                payload=payload,
            )
        ]


@register_connector("pmc_oa")
class PmcOaConnector(BaseKnowledgeConnector):
    """PMC full text via NCBI E-utilities efetch (db=pmc); bulk sync uses PMC Cloud operator script."""

    source_id = "pmc_oa"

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

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        pmcid = query.removeprefix("record_id:").strip() or query.strip()
        if not pmcid.upper().startswith("PMC"):
            pmcid = f"PMC{pmcid}"
        numeric = pmcid.replace("PMC", "").strip()
        params = {
            "db": "pmc",
            "id": numeric,
            "retmode": "xml",
            **ncbi_request_params(self._platform),
        }
        xml_text = self._egress.get_text(f"{self._cfg.base_url}efetch.fcgi", params=params)
        root = ET.fromstring(xml_text)
        title = _first_text(root, ".//article-title") or f"PMC {pmcid}"
        license_node = _first_text(root, ".//license") or "oa"
        payload = {"pmcid": pmcid, "raw_xml_excerpt": xml_text[:512]}
        return [
            KnowledgeRecord(
                source_id=self.source_id,
                record_id=pmcid,
                title=title,
                url=f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/",
                retrieved_at=utc_now_iso(),
                source_version=license_node,
                licence=self.licence,
                payload=payload,
            )
        ]


@register_connector("pubtator3")
class PubTator3Connector(BaseKnowledgeConnector):
    source_id = "pubtator3"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        if q.isdigit():
            url = f"{self._cfg.base_url}publications/export/biocxml?pmids={q}"
            text = self._egress.get_text(url)
            payload = {"pmid": q, "biocxml_excerpt": text[:512]}
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q,
                    title=f"PubTator3 annotations PMID {q}",
                    url=f"https://pubmed.ncbi.nlm.nih.gov/{q}/",
                    retrieved_at=utc_now_iso(),
                    source_version="pubtator3",
                    licence=self.licence,
                    payload=payload,
                )
            ]
        url = f"{self._cfg.base_url}entity/autocomplete/"
        doc = self._egress.get_json(url, params={"query": q, "concept": "chemical"})
        entities = doc if isinstance(doc, list) else doc.get("entities") or []
        out: List[KnowledgeRecord] = []
        for ent in entities[:5]:
            eid = str(ent.get("id") or ent.get("identifier") or q)
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=eid,
                    title=str(ent.get("name") or eid),
                    url=f"{self._cfg.base_url}entity/{quote(eid)}",
                    retrieved_at=utc_now_iso(),
                    source_version="pubtator3",
                    licence=self.licence,
                    payload=dict(ent),
                )
            )
        return out


@register_connector("clinicaltrials_v2")
class ClinicalTrialsV2Connector(BaseKnowledgeConnector):
    source_id = "clinicaltrials_v2"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        if re.match(r"^NCT\d+$", q, re.I):
            doc = self._egress.get_json(f"{self._cfg.base_url}studies/{q.upper()}")
            study = doc.get("protocolSection") or doc
            title = (
                ((study.get("identificationModule") or {}).get("briefTitle"))
                or doc.get("briefTitle")
                or q
            )
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q.upper(),
                    title=str(title),
                    url=f"https://clinicaltrials.gov/study/{q.upper()}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("version") or "v2"),
                    licence=self.licence,
                    payload=doc if isinstance(doc, dict) else {"study": study},
                )
            ]
        doc = self._egress.get_json(f"{self._cfg.base_url}studies", params={"query.term": q, "pageSize": 5})
        studies = doc.get("studies") or []
        out: List[KnowledgeRecord] = []
        for study in studies:
            ident = (study.get("protocolSection") or {}).get("identificationModule") or {}
            nct = str(ident.get("nctId") or "")
            title = str(ident.get("briefTitle") or nct)
            if not nct:
                continue
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=nct,
                    title=title,
                    url=f"https://clinicaltrials.gov/study/{nct}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("version") or "v2"),
                    licence=self.licence,
                    payload=study,
                )
            )
        return out


@register_connector("dailymed")
class DailyMedConnector(BaseKnowledgeConnector):
    source_id = "dailymed"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        if re.match(r"^[0-9a-f-]{36}$", q, re.I):
            doc = self._egress.get_json(f"{self._cfg.base_url}spls/{q}.json")
            title = str(doc.get("title") or doc.get("openfda", {}).get("brand_name", [""])[0] or q)
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q,
                    title=title,
                    url=f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={q}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("published_date") or "unknown"),
                    licence=self.licence,
                    payload=doc,
                )
            ]
        doc = self._egress.get_json(f"{self._cfg.base_url}spls.json", params={"drug_name": q})
        rows = doc.get("data") or doc.get("spls") or []
        out: List[KnowledgeRecord] = []
        for row in rows[:5]:
            setid = str(row.get("setid") or row.get("id") or "")
            if not setid:
                continue
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=setid,
                    title=str(row.get("title") or row.get("drug_name") or setid),
                    url=f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={setid}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(row.get("published_date") or "unknown"),
                    licence=self.licence,
                    payload=dict(row),
                )
            )
        return out


@register_connector("rxnorm")
class RxNormConnector(BaseKnowledgeConnector):
    source_id = "rxnorm"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        if q.isdigit():
            doc = self._egress.get_json(f"{self._cfg.base_url}rxcui/{q}/properties.json")
            props = (doc.get("properties") or doc) if isinstance(doc, dict) else {}
            name = str(props.get("name") or f"RxCUI {q}")
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q,
                    title=name,
                    url=f"https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm={q}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(props.get("tty") or "rxnorm"),
                    licence=self.licence,
                    payload=doc,
                )
            ]
        doc = self._egress.get_json(f"{self._cfg.base_url}drugs.json", params={"name": q})
        groups = ((doc.get("drugGroup") or {}).get("conceptGroup") or []) if isinstance(doc, dict) else []
        out: List[KnowledgeRecord] = []
        for group in groups:
            for concept in group.get("conceptProperties") or []:
                rxcui = str(concept.get("rxcui") or "")
                if not rxcui:
                    continue
                out.append(
                    KnowledgeRecord(
                        source_id=self.source_id,
                        record_id=rxcui,
                        title=str(concept.get("name") or rxcui),
                        url=f"https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm={rxcui}",
                        retrieved_at=utc_now_iso(),
                        source_version=str(concept.get("tty") or "rxnorm"),
                        licence=self.licence,
                        payload=dict(concept),
                    )
                )
        return out[:5]


@register_connector("medlineplus_connect")
class MedlinePlusConnectConnector(BaseKnowledgeConnector):
    source_id = "medlineplus_connect"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        # ICD-10-CM code lookup (synthetic rehearsal).
        params = {"mainSearchCriteria.v.c": "2.16.840.1.113883.6.90", "mainSearchCriteria.v.cs": q, "informationRecipient.languageCode.c": "en"}
        doc = self._egress.get_json(self._cfg.base_url, params=params)
        entries = doc.get("feed", {}).get("entry", []) if isinstance(doc, dict) else []
        if isinstance(entries, dict):
            entries = [entries]
        out: List[KnowledgeRecord] = []
        for entry in entries[:5]:
            rid = str(entry.get("id") or q)
            title = str(((entry.get("title") or {}).get("$t")) or entry.get("title") or rid)
            payload = dict(entry)
            if q.startswith("ar:"):
                payload["arabic_glossary_hint"] = "use local configs/medical i18n glossary for Arabic patient education"
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=rid,
                    title=title,
                    url=str(entry.get("link", {}).get("href") or "https://medlineplus.gov/"),
                    retrieved_at=utc_now_iso(),
                    source_version="medlineplus_connect",
                    licence=self.licence,
                    payload=payload,
                )
            )
        if not out:
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q,
                    title=f"MedlinePlus topic {q}",
                    url="https://medlineplus.gov/",
                    retrieved_at=utc_now_iso(),
                    source_version="medlineplus_connect",
                    licence=self.licence,
                    payload={"code": q, "language": "en"},
                )
            ]
        return out


@register_connector("dsld")
class DsldConnector(BaseKnowledgeConnector):
    source_id = "dsld"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        if q.isdigit():
            doc = self._egress.get_json(f"{self._cfg.base_url}label/{q}.json")
            title = str(doc.get("fullName") or doc.get("brandName") or f"DSLD {q}")
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q,
                    title=title,
                    url=f"https://dsld.od.nih.gov/label/{q}",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("dateUpdated") or "dsld"),
                    licence=self.licence,
                    payload=doc,
                )
            ]
        doc = self._egress.get_json(f"{self._cfg.base_url}search", params={"q": q})
        hits = doc.get("hits") or doc.get("labels") or []
        out: List[KnowledgeRecord] = []
        for row in hits[:5]:
            lid = str(row.get("id") or row.get("dsldId") or "")
            if not lid:
                continue
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=lid,
                    title=str(row.get("fullName") or lid),
                    url=f"https://dsld.od.nih.gov/label/{lid}",
                    retrieved_at=utc_now_iso(),
                    source_version="dsld",
                    licence=self.licence,
                    payload=dict(row),
                )
            )
        return out


@register_connector("usda_fdc")
class UsdaFdcConnector(BaseKnowledgeConnector):
    source_id = "usda_fdc"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        import os

        q = query.removeprefix("record_id:").strip() or query.strip()
        api_key = (os.environ.get(self._cfg.api_key_env or "USDA_FDC_API_KEY") or "").strip()
        params: Dict[str, Any] = {}
        if api_key:
            params["api_key"] = api_key
        if q.isdigit():
            doc = self._egress.get_json(f"{self._cfg.base_url}food/{q}", params=params)
            title = str(doc.get("description") or f"FDC {q}")
            return [
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=q,
                    title=title,
                    url=f"https://fdc.nal.usda.gov/fdc-app.html#/food-details/{q}/",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("publicationDate") or "fdc"),
                    licence=self.licence,
                    payload=doc,
                )
            ]
        params["query"] = q
        doc = self._egress.get_json(f"{self._cfg.base_url}foods/search", params=params)
        foods = doc.get("foods") or []
        out: List[KnowledgeRecord] = []
        for food in foods[:5]:
            fid = str(food.get("fdcId") or "")
            if not fid:
                continue
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=fid,
                    title=str(food.get("description") or fid),
                    url=f"https://fdc.nal.usda.gov/fdc-app.html#/food-details/{fid}/",
                    retrieved_at=utc_now_iso(),
                    source_version=str(doc.get("totalHits") or "fdc"),
                    licence=self.licence,
                    payload=dict(food),
                )
            )
        return out


@register_connector("openfda")
class OpenFdaConnector(BaseKnowledgeConnector):
    """openFDA label, FAERS events, enforcement (drug/food), and NDC search."""

    source_id = "openfda"

    _ENDPOINT_PREFIX = frozenset(
        {"label", "drug/event", "drug/enforcement", "food/enforcement", "ndc", "drug/ndc"}
    )

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence

    def _parse_query(self, query: str) -> tuple[str, str]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        if q.startswith("endpoint:"):
            _, rest = q.split(":", 1)
            if " " in rest:
                endpoint, term = rest.split(None, 1)
            else:
                endpoint, term = rest, ""
            return endpoint.strip().lower(), term.strip()
        for prefix in self._ENDPOINT_PREFIX:
            key = f"{prefix}:"
            if q.lower().startswith(key):
                return prefix, q[len(key) :].strip()
        return "label", q

    def _search_param(self, endpoint: str, term: str) -> dict[str, str]:
        if endpoint in {"ndc", "drug/ndc"}:
            return {"search": f'product_ndc:"{term}"' if term else "*", "limit": "5"}
        if endpoint == "drug/event":
            return {
                "search": f'patient.drug.medicinalproduct:"{term}"' if term else "receivedate:[20240101+TO+20241231]",
                "limit": "5",
            }
        if endpoint == "drug/enforcement":
            return {"search": f'product_description:"{term}"' if term else "status:Ongoing", "limit": "5"}
        if endpoint == "food/enforcement":
            return {
                "search": f'product_description:"{term}"' if term else "status:Ongoing",
                "limit": "5",
            }
        return {"search": f'openfda.brand_name:"{term}"' if term else "*", "limit": "5"}

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        endpoint, term = self._parse_query(query)
        if endpoint in {"ndc", "drug/ndc"}:
            path = "drug/ndc.json"
        elif endpoint == "label":
            path = "drug/label.json"
        elif endpoint in self._ENDPOINT_PREFIX:
            path = f"{endpoint}.json"
        else:
            path = "drug/label.json"
        params = self._search_param(endpoint, term)
        doc = self._egress.get_json(f"{self._cfg.base_url}{path}", params=params)
        results = doc.get("results") or []
        out: List[KnowledgeRecord] = []
        for row in results:
            rid = str(row.get("id") or row.get("set_id") or row.get("recall_number") or json.dumps(row, sort_keys=True)[:16])
            title = self._title_for(endpoint, row, term)
            payload = dict(row)
            payload["openfda_endpoint"] = endpoint
            if endpoint == "drug/event":
                payload["faers_signal_notice"] = (
                    "FAERS counts are disproportionality signals only — not evidence of causation."
                )
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=rid,
                    title=title,
                    url="https://open.fda.gov/",
                    retrieved_at=utc_now_iso(),
                    source_version=f"openfda:{endpoint}",
                    licence=self.licence,
                    payload=payload,
                )
            )
        return out

    @staticmethod
    def _title_for(endpoint: str, row: Dict[str, Any], term: str) -> str:
        if endpoint == "label":
            brand = (row.get("openfda") or {}).get("brand_name", ["unknown"])[0]
            return str(brand)
        if endpoint == "drug/event":
            return str(row.get("safetyreportid") or f"FAERS signal {term or 'query'}")
        if endpoint in {"drug/enforcement", "food/enforcement"}:
            return str(row.get("product_description") or row.get("recall_number") or "enforcement")
        if endpoint in {"ndc", "drug/ndc"}:
            return str((row.get("openfda") or {}).get("brand_name", ["NDC"])[0])
        return str(row.get("id") or term or "openfda")


@register_connector("clinpgx")
class ClinPgxConnector(BaseKnowledgeConnector):
    source_id = "clinpgx"

    def __init__(self, *, cfg: KnowledgeSourceConfig, egress: KnowledgeEgressClient) -> None:
        self._cfg = cfg
        self._egress = egress
        self.licence = cfg.licence
        self._attribution = cfg.attribution or "ClinPGx — CC BY-SA 4.0"

    def fetch(self, query: str) -> List[KnowledgeRecord]:
        q = query.removeprefix("record_id:").strip() or query.strip()
        doc = self._egress.get_json(f"{self._cfg.base_url}gene", params={"q": q})
        data = doc.get("data") if isinstance(doc, dict) else doc
        rows = data if isinstance(data, list) else [data] if data else []
        out: List[KnowledgeRecord] = []
        for row in rows[:5]:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("id") or row.get("symbol") or q)
            title = str(row.get("symbol") or row.get("name") or rid)
            payload = dict(row)
            payload["attribution"] = self._attribution
            out.append(
                KnowledgeRecord(
                    source_id=self.source_id,
                    record_id=rid,
                    title=title,
                    url=f"https://www.clinpgx.org/gene/{quote(rid)}",
                    retrieved_at=utc_now_iso(),
                    source_version="clinpgx",
                    licence=self.licence,
                    payload=payload,
                )
            )
        return out
