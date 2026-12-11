"""Medplum FHIR R4 client for synthetic staging — injectable transport for recorded tests."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

from src.medical.config import load_fhir_backend_config
from src.medical.inference_providers.transport import HttpRequest, HttpResponse, TransportFn


class MedplumClientError(Exception):
    def __init__(self, code: str, *, status: Optional[int] = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class MedplumStagingSettings:
    base_url: str
    fhir_path: str
    token_path: str
    client_id: str
    client_secret: str

    def fhir_base(self) -> str:
        base = self.base_url.rstrip("/")
        path = self.fhir_path if self.fhir_path.startswith("/") else f"/{self.fhir_path}"
        return f"{base}{path}"

    def token_url(self) -> str:
        suffix = self.token_path if self.token_path.startswith("/") else f"/{self.token_path}"
        return urljoin(self.base_url.rstrip("/") + "/", suffix.lstrip("/"))


def resolve_medplum_staging_settings(
    cfg: Optional[Mapping[str, Any]] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> MedplumStagingSettings:
    """Fail closed when operator credentials or base URL are missing in live mode."""
    doc = dict(cfg or load_fhir_backend_config())
    block = doc.get("medplum_staging") or {}
    if not isinstance(block, dict):
        raise MedplumClientError("medplum_staging_config_missing")
    env = environ if environ is not None else os.environ
    base_env = str(block.get("base_url_env") or "S3M_MEDX_MEDPLUM_BASE_URL")
    base_url = (str(env.get(base_env)) or "").strip()
    if not base_url:
        base_url = str(block.get("default_base_url") or "").strip()
    oauth = block.get("oauth") or {}
    client_id_env = str(oauth.get("client_id_env") or "S3M_MEDX_MEDPLUM_CLIENT_ID")
    secret_env = str(oauth.get("client_secret_env") or "S3M_MEDX_MEDPLUM_CLIENT_SECRET")
    client_id = (str(env.get(client_id_env)) or "").strip()
    client_secret = (str(env.get(secret_env)) or "").strip()
    if not base_url:
        raise MedplumClientError("medplum_base_url_missing")
    if not client_id or not client_secret:
        raise MedplumClientError("medplum_oauth_credentials_missing")
    return MedplumStagingSettings(
        base_url=base_url,
        fhir_path=str(block.get("fhir_path") or "/fhir/R4"),
        token_path=str(oauth.get("token_path") or "/oauth2/token"),
        client_id=client_id,
        client_secret=client_secret,
    )


def _urllib_transport(request: HttpRequest) -> HttpResponse:
    req = Request(
        request.url,
        data=request.body if request.body else None,
        method=request.method.upper(),
        headers=dict(request.headers),
    )
    try:
        with urlopen(req, timeout=30) as resp:  # noqa: S310 — operator egress only
            body = resp.read()
            return HttpResponse(status=int(getattr(resp, "status", 200)), body=body)
    except HTTPError as exc:
        return HttpResponse(status=int(exc.code), body=exc.read())


@dataclass
class MedplumFhirClient:
    settings: MedplumStagingSettings
    transport: TransportFn
    _access_token: Optional[str] = None

    @classmethod
    def from_settings(
        cls,
        settings: MedplumStagingSettings,
        *,
        transport: Optional[TransportFn] = None,
    ) -> "MedplumFhirClient":
        return cls(settings=settings, transport=transport or _urllib_transport)

    def _request(self, method: str, url: str, *, body: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None) -> HttpResponse:
        hdrs = {"Accept": "application/fhir+json"}
        if headers:
            hdrs.update(headers)
        if body is not None:
            hdrs.setdefault("Content-Type", "application/fhir+json")
        return self.transport(HttpRequest(method=method, url=url, headers=hdrs, body=body or b""))

    def authenticate(self) -> str:
        form = urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self.settings.client_id,
                "client_secret": self.settings.client_secret,
            }
        ).encode("utf-8")
        resp = self._request(
            "POST",
            self.settings.token_url(),
            body=form,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        if resp.status >= 400:
            raise MedplumClientError("oauth_token_failed", status=resp.status)
        payload = resp.json()
        token = str(payload.get("access_token") or "").strip()
        if not token:
            raise MedplumClientError("oauth_token_empty")
        self._access_token = token
        return token

    def _auth_headers(self) -> Dict[str, str]:
        if not self._access_token:
            self.authenticate()
        assert self._access_token
        return {"Authorization": f"Bearer {self._access_token}", "Accept": "application/fhir+json"}

    def read_patient_everything(self, patient_id: str) -> Dict[str, Any]:
        """FHIR Patient $everything — synthetic cohort rehearsal surface."""
        pid = patient_id.split("/")[-1]
        url = f"{self.settings.fhir_base()}/Patient/{pid}/$everything"
        resp = self._request("GET", url, headers=self._auth_headers())
        if resp.status >= 400:
            raise MedplumClientError("patient_everything_failed", status=resp.status)
        data = resp.json()
        if not isinstance(data, dict) or data.get("resourceType") != "Bundle":
            raise MedplumClientError("patient_everything_not_bundle")
        return data

    def conditional_create(self, resource: Dict[str, Any], *, search: str) -> HttpResponse:
        """Idempotent create using If-None-Exist (synthetic load rehearsals)."""
        url = f"{self.settings.fhir_base()}/{resource.get('resourceType')}"
        if search.startswith("?"):
            url = f"{url}{search}"
        else:
            url = f"{url}?{search}"
        body = json.dumps(resource).encode("utf-8")
        headers = self._auth_headers()
        headers["Content-Type"] = "application/fhir+json"
        headers["If-None-Exist"] = search.lstrip("?")
        return self._request("POST", url, body=body, headers=headers)
