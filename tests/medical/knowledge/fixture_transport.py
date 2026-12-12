"""Map knowledge connector HTTP calls to recorded fixtures — no live network in tests."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import httpx

_REPO = Path(__file__).resolve().parents[3]
_FIXTURE_ROOT = _REPO / "fixtures" / "medical" / "knowledge"


def _load(path: Path) -> httpx.Response:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return httpx.Response(200, json=json.loads(text))
    return httpx.Response(200, text=text, headers={"content-type": "application/xml"})


class FixtureKnowledgeTransport(httpx.BaseTransport):
    def __init__(self) -> None:
        self._clinvar_mode = "baseline"

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = (urlparse(str(request.url)).hostname or "").lower()
        path = urlparse(str(request.url)).path.lower()
        if host == "evil.example":
            return httpx.Response(418, text="blocked")

        if host == "eutils.ncbi.nlm.nih.gov":
            q = (urlparse(str(request.url)).query or "").lower()
            if "db=clinvar" in q:
                if "esearch" in path:
                    if "reclass" in q or "2026.02" in q:
                        self._clinvar_mode = "reclass"
                    return _load(_FIXTURE_ROOT / "clinvar" / "esearch.json")
                if self._clinvar_mode == "reclass":
                    return _load(_FIXTURE_ROOT / "clinvar" / "esummary_reclass.json")
                return _load(_FIXTURE_ROOT / "clinvar" / "esummary.json")
            if "esearch" in path:
                return _load(_FIXTURE_ROOT / "pubmed" / "esearch.json")
            if "db=pmc" in str(request.url).lower():
                return _load(_FIXTURE_ROOT / "pmc_oa" / "efetch.xml")
            return _load(_FIXTURE_ROOT / "pubmed" / "efetch.xml")
        if host == "www.ncbi.nlm.nih.gov":
            if "pubtator3" in path:
                if "biocxml" in path:
                    return _load(_FIXTURE_ROOT / "pubtator3" / "bioc.xml")
                return _load(_FIXTURE_ROOT / "pubtator3" / "entities.json")
        if host == "clinicaltrials.gov":
            if "/studies/nct" in path:
                return _load(_FIXTURE_ROOT / "clinicaltrials_v2" / "study.json")
            return _load(_FIXTURE_ROOT / "clinicaltrials_v2" / "search.json")
        if host == "dailymed.nlm.nih.gov":
            if "spls/" in path:
                return _load(_FIXTURE_ROOT / "dailymed" / "spl.json")
            return _load(_FIXTURE_ROOT / "dailymed" / "search.json")
        if host == "rxnav.nlm.nih.gov":
            if "/rxcui/" in path:
                return _load(_FIXTURE_ROOT / "rxnorm" / "properties.json")
            return _load(_FIXTURE_ROOT / "rxnorm" / "drugs.json")
        if host == "connect.medlineplus.gov":
            return _load(_FIXTURE_ROOT / "medlineplus_connect" / "response.json")
        if host == "dsld.od.nih.gov":
            if "/label/" in path:
                return _load(_FIXTURE_ROOT / "dsld" / "label.json")
            return _load(_FIXTURE_ROOT / "dsld" / "search.json")
        if host == "api.nal.usda.gov":
            if "/food/" in path:
                return _load(_FIXTURE_ROOT / "usda_fdc" / "food.json")
            return _load(_FIXTURE_ROOT / "usda_fdc" / "search.json")
        if host == "api.fda.gov":
            if "drug/event" in path:
                return _load(_FIXTURE_ROOT / "openfda" / "drug_event.json")
            if "drug/enforcement" in path:
                return _load(_FIXTURE_ROOT / "openfda" / "drug_enforcement.json")
            if "food/enforcement" in path:
                return _load(_FIXTURE_ROOT / "openfda" / "food_enforcement.json")
            return _load(_FIXTURE_ROOT / "openfda" / "labels.json")
        if host == "api.clinpgx.org":
            return _load(_FIXTURE_ROOT / "clinpgx" / "gene.json")
        if host == "gnomad.broadinstitute.org":
            return _load(_FIXTURE_ROOT / "gnomad" / "variant.json")
        if host == "api.clinicalgenome.org":
            if "validity" in path or "gene" in path:
                return _load(_FIXTURE_ROOT / "clingen" / "gene_validity.json")
            return _load(_FIXTURE_ROOT / "clingen" / "allele.json")
        if host == "civicdb.org":
            return _load(_FIXTURE_ROOT / "civic" / "evidence.json")
        if host == "rest.ensembl.org":
            return _load(_FIXTURE_ROOT / "ensembl_vep" / "vep.json")
        if host == "cpicpgx.org":
            body = (request.content or b"").decode("utf-8", errors="ignore")
            if "disagree" in body or "disagree" in path:
                return _load(_FIXTURE_ROOT / "cpic" / "gene_cyp2c19_disagree.json")
            return _load(_FIXTURE_ROOT / "cpic" / "gene_cyp2c19.json")
        if host == "api.platform.opentargets.org":
            return _load(_FIXTURE_ROOT / "open_targets" / "search.json")
        if host == "www.ebi.ac.uk":
            return _load(_FIXTURE_ROOT / "gwas_catalog" / "study.json")
        if host == "www.pgscatalog.org":
            return _load(_FIXTURE_ROOT / "pgs_catalog" / "search.json")
        return httpx.Response(404, text=f"no fixture for {host}{path}")
