"""Map terminology connector HTTP to recorded fixtures — no network in unit tests."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

import httpx

_REPO = Path(__file__).resolve().parents[3]
_KNOWLEDGE = _REPO / "fixtures" / "medical" / "knowledge"


def _json(path: Path) -> httpx.Response:
    return httpx.Response(200, json=json.loads(path.read_text(encoding="utf-8")))


class TerminologyFixtureTransport(httpx.BaseTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = (urlparse(str(request.url)).hostname or "").lower()
        path = urlparse(str(request.url)).path.lower()

        if host == "id.nlm.nih.gov":
            if "/mesh/d" in path or ".json" in path:
                return _json(_KNOWLEDGE / "mesh" / "D003920.json")
            return _json(_KNOWLEDGE / "mesh" / "search.json")
        if host == "id.who.int" or host == "icd.who.int":
            if "/entity/" in path and "search" not in path:
                return _json(_KNOWLEDGE / "icd11" / "search.json")
            if "token" in path:
                return httpx.Response(200, json={"access_token": "fixture-token"})
            return _json(_KNOWLEDGE / "icd11" / "search.json")
        if host == "fhir.loinc.org":
            return httpx.Response(
                200,
                json={
                    "resourceType": "Parameters",
                    "parameter": [
                        {"name": "display", "valueString": "Glucose [Mass/volume] in Serum or Plasma"}
                    ],
                },
            )
        if host == "uts-ws.nlm.nih.gov":
            return _json(_KNOWLEDGE / "umls" / "search.json")
        if host == "clinicaltables.nlm.nih.gov":
            return httpx.Response(
                200,
                json=[
                    ["Polyuria", "Increased urine output", "", "HP:0000103"],
                    ["Hypertension", "", "", "HP:0000822"],
                ],
            )
        return httpx.Response(404, text="fixture not mapped")
