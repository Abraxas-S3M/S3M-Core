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
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = (urlparse(str(request.url)).hostname or "").lower()
        path = urlparse(str(request.url)).path.lower()
        if host == "evil.example":
            return httpx.Response(418, text="blocked")

        if host == "eutils.ncbi.nlm.nih.gov":
            if "esearch" in path:
                return _load(_FIXTURE_ROOT / "pubmed" / "esearch.json")
            return _load(_FIXTURE_ROOT / "pubmed" / "efetch.xml")
        if host == "www.ncbi.nlm.nih.gov":
            if "pubtator3" in path:
                if "biocxml" in path:
                    return _load(_FIXTURE_ROOT / "pubtator3" / "bioc.xml")
                return _load(_FIXTURE_ROOT / "pubtator3" / "entities.json")
            return _load(_FIXTURE_ROOT / "pmc_oa" / "oa.json")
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
            return _load(_FIXTURE_ROOT / "openfda" / "labels.json")
        if host == "api.clinpgx.org":
            return _load(_FIXTURE_ROOT / "clinpgx" / "gene.json")
        return httpx.Response(404, text=f"no fixture for {host}{path}")
