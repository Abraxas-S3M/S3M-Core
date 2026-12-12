"""FHIR Parameters envelopes for CodeSystem $lookup / $translate / search."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.terminology.models import Concept, TranslateResult


def _param_string(name: str, value: str) -> Dict[str, Any]:
    return {"name": name, "valueString": value}


def _param_code(name: str, value: str) -> Dict[str, Any]:
    return {"name": name, "valueCode": value}


def _param_coding(concept: Concept) -> Dict[str, Any]:
    return {
        "name": "match",
        "part": [
            _param_code("system", concept.system),
            _param_code("code", concept.code),
            _param_string("display", concept.display),
        ],
    }


def build_parameters_response(parameters: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"resourceType": "Parameters", "parameter": parameters}


def lookup_response(concept: Optional[Concept], *, found: bool) -> Dict[str, Any]:
    params: List[Dict[str, Any]] = [
        _param_code("result", "true" if found else "false"),
    ]
    if concept:
        params.append(_param_coding(concept))
        if concept.synonyms:
            for idx, syn in enumerate(concept.synonyms[:10]):
                params.append(_param_string(f"synonym-{idx}", syn))
        params.append(_param_string("version", concept.source_version or "unknown"))
        params.append(_param_string("licence", concept.licence or ""))
    params.append(_param_string("draft_notice", concept.draft_notice if concept else "DRAFT — clinician review required"))
    return build_parameters_response(params)


def translate_response(result: TranslateResult) -> Dict[str, Any]:
    params: List[Dict[str, Any]] = [
        _param_coding(result.source),
        _param_code("ambiguous", "true" if result.ambiguous else "false"),
    ]
    for concept in result.targets:
        params.append(_param_coding(concept))
    params.append(_param_string("draft_notice", result.draft_notice))
    return build_parameters_response(params)


def search_response(concepts: List[Concept]) -> Dict[str, Any]:
    params: List[Dict[str, Any]] = [_param_code("count", str(len(concepts)))]
    for concept in concepts:
        params.append(_param_coding(concept))
    params.append(_param_string("draft_notice", "DRAFT — clinician review required"))
    return build_parameters_response(params)


def parse_lookup_request(body: Dict[str, Any]) -> tuple[str, str]:
    system, code = "", ""
    for part in body.get("parameter") or []:
        if not isinstance(part, dict):
            continue
        name = str(part.get("name") or "")
        if name == "system":
            system = str(part.get("valueCode") or part.get("valueUri") or part.get("valueString") or "")
        elif name == "code":
            code = str(part.get("valueCode") or part.get("valueString") or "")
    if not system or not code:
        raise ValueError("lookup requires system and code parameters")
    return system, code


def parse_translate_request(body: Dict[str, Any]) -> tuple[str, str, str]:
    code, from_system, to_system = "", "", ""
    for part in body.get("parameter") or []:
        if not isinstance(part, dict):
            continue
        name = str(part.get("name") or "")
        if name == "code":
            code = str(part.get("valueCode") or part.get("valueString") or "")
        elif name == "system":
            from_system = str(part.get("valueCode") or part.get("valueUri") or part.get("valueString") or "")
        elif name in ("target", "targetSystem"):
            to_system = str(part.get("valueCode") or part.get("valueUri") or part.get("valueString") or "")
    if not code or not from_system or not to_system:
        raise ValueError("translate requires code, system, and target parameters")
    return code, from_system, to_system
