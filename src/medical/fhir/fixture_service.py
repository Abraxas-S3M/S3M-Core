"""Local synthetic FHIR fixture service — read-only paginated envelope delivery for rehearsal."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any, Dict, Mapping, Optional, Set
from urllib.parse import parse_qs, urlparse

from src.medical.fhir.fixture_catalog import FixtureCatalog, FixturePage, load_fixture_catalog
from src.medical.fhir.staging_config import (
    fixture_auth_expired,
    load_fhir_staging_local_config,
    resolve_fixture_bearer_token,
)

LOGGER = logging.getLogger(__name__)


class FixtureServiceError(Exception):
    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass
class LocalFixtureFhirService:
    """In-process simulator; same contract as the optional HTTP fixture listener."""

    catalog: FixtureCatalog
    bearer_token: str
    fail_page_ids: Set[str] = field(default_factory=set)
    duplicate_page_ids: Set[str] = field(default_factory=set)
    deliver_out_of_order: bool = False
    auth_expired: bool = False

    @classmethod
    def from_config(cls, cfg: Optional[Mapping[str, Any]] = None) -> "LocalFixtureFhirService":
        doc = dict(cfg or load_fhir_staging_local_config())
        fs = doc.get("fixture_service") or {}
        catalog_path = str(fs.get("catalog_path") or "fixtures/medical/fhir/staging_rehearsal/catalog.json")
        catalog = load_fixture_catalog(catalog_path)
        sim = fs.get("simulation") or {}
        return cls(
            catalog=catalog,
            bearer_token=resolve_fixture_bearer_token(doc),
            fail_page_ids=set(sim.get("fail_page_ids") or []),
            duplicate_page_ids=set(sim.get("duplicate_page_ids") or []),
            deliver_out_of_order=bool(sim.get("deliver_out_of_order")),
            auth_expired=bool(sim.get("auth_expired")),
        )

    def _authorize(self, authorization_header: Optional[str]) -> None:
        if self.auth_expired or fixture_auth_expired():
            raise FixtureServiceError("fixture_credentials_expired", HTTPStatus.UNAUTHORIZED)
        expected = f"Bearer {self.bearer_token}"
        if (authorization_header or "").strip() != expected:
            raise FixtureServiceError("authorization_rejected", HTTPStatus.FORBIDDEN)

    def fetch_page(self, *, cursor: Optional[str], authorization_header: Optional[str]) -> Dict[str, Any]:
        self._authorize(authorization_header)
        if self.deliver_out_of_order and cursor is None:
            page = self._out_of_order_first_page()
        else:
            page = self.catalog.page_by_cursor(cursor)
        if page is None:
            raise FixtureServiceError("invalid_cursor", HTTPStatus.NOT_FOUND)
        if page.page_id in self.fail_page_ids:
            raise FixtureServiceError("simulated_page_failure", HTTPStatus.SERVICE_UNAVAILABLE)
        payload = self._page_payload(page)
        if page.page_id in self.duplicate_page_ids:
            payload["duplicate_delivery"] = True
        return payload

    def _out_of_order_first_page(self) -> FixturePage:
        # Late-update rehearsal: deliver amended revision before original when flag set.
        for page in reversed(self.catalog.pages):
            if page.page_id == "page-demo06-amended":
                return page
        return self.catalog.pages[0]

    def _page_payload(self, page: FixturePage) -> Dict[str, Any]:
        return {
            "catalog_version": self.catalog.catalog_version,
            "trusted_source_id": self.catalog.trusted_source_id,
            "source_adapter_id": self.catalog.source_adapter_id,
            "page_id": page.page_id,
            "sequence": page.sequence,
            "next_cursor": self.catalog.resolve_next_cursor(page),
            "envelope": page.envelope,
        }

    def replay_page(self, page_id: str, *, authorization_header: Optional[str]) -> Dict[str, Any]:
        self._authorize(authorization_header)
        for page in self.catalog.pages:
            if page.page_id == page_id:
                return self._page_payload(page)
        raise FixtureServiceError("unknown_page_id", HTTPStatus.NOT_FOUND)

    def ensure_authorized(self, authorization_header: Optional[str]) -> None:
        """Fail closed on bad fixture credentials without returning auth-tainted payloads."""
        self._authorize(authorization_header)

    def fetch_capability_metadata(self, *, authorization_header: Optional[str]) -> Dict[str, Any]:
        """Return server-advertised capability statement only — no clinical payload."""
        self._authorize(authorization_header)
        stmt = self.catalog.capability_statement
        if not stmt:
            raise FixtureServiceError("capability_metadata_unavailable", HTTPStatus.NOT_FOUND)
        return dict(stmt)


def fixture_replay_summary(service: LocalFixtureFhirService, page_id: str) -> Dict[str, Any]:
    """Operator-safe replay metadata — digest and ids only, no clinical payload or credentials."""
    from src.medical.fhir.store import content_digest

    for page in service.catalog.pages:
        if page.page_id != page_id:
            continue
        envelope = page.envelope
        bundle = envelope.get("bundle") if isinstance(envelope.get("bundle"), dict) else {}
        return {
            "page_id": str(page.page_id),
            "sequence": int(page.sequence),
            "trusted_source_id": str(service.catalog.trusted_source_id),
            "source_adapter_id": str(envelope.get("source_adapter_id") or ""),
            "import_idempotency_key": str(envelope.get("import_idempotency_key") or ""),
            "bundle_digest": content_digest(bundle),
        }
    raise FixtureServiceError("unknown_page_id", HTTPStatus.NOT_FOUND)


def serve_http_fixture_request(
    service: LocalFixtureFhirService,
    *,
    method: str,
    path: str,
    headers: Mapping[str, str],
) -> tuple[int, Dict[str, Any]]:
    """Minimal FHIR fixture routing for stdlib HTTP server harness."""
    try:
        if method != "GET":
            return HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method_not_allowed"}
        parsed = urlparse(path)
        if parsed.path == "/fhir/staging/capabilities":
            auth = headers.get("Authorization") or headers.get("authorization")
            body = service.fetch_capability_metadata(authorization_header=auth)
            return HTTPStatus.OK, body
        if parsed.path != "/fhir/staging/pages":
            return HTTPStatus.NOT_FOUND, {"error": "not_found"}
        qs = parse_qs(parsed.query)
        cursor_list = qs.get("_cursor") or qs.get("cursor") or []
        cursor = cursor_list[0] if cursor_list else None
        auth = headers.get("Authorization") or headers.get("authorization")
        body = service.fetch_page(cursor=cursor, authorization_header=auth)
        return HTTPStatus.OK, body
    except FixtureServiceError as exc:
        LOGGER.debug("fixture_service_error code=%s", exc.code)
        return exc.status, {"error": exc.code}
    except Exception:
        LOGGER.exception("fixture_service_internal_error")
        return HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_error"}


def start_fixture_http_server(
    service: LocalFixtureFhirService,
    *,
    host: str = "127.0.0.1",
    port: int = 18765,
) -> Any:
    """Start background local fixture listener for operator rehearsal."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            LOGGER.debug("fixture_http " + fmt, *args)

        def do_GET(self) -> None:
            status, body = serve_http_fixture_request(
                service,
                method="GET",
                path=self.path,
                headers=dict(self.headers.items()),
            )
            payload = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer((host, port), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server