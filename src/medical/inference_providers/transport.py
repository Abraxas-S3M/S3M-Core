"""Injectable HTTP transport for MEDX provider adapters (recorded exchanges in tests)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional
from urllib.error import HTTPError
from urllib.parse import urlparse


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: Dict[str, str]
    body: bytes


@dataclass
class HttpResponse:
    status: int
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


TransportFn = Callable[[HttpRequest], HttpResponse]


@dataclass
class RecordedExchange:
    method: str
    url_suffix: str
    status: int
    response: Dict[str, Any]
    request_contains: Optional[str] = None

    def matches(self, request: HttpRequest) -> bool:
        if request.method.upper() != self.method.upper():
            return False
        path = urlparse(request.url).path
        if not path.endswith(self.url_suffix) and self.url_suffix not in path:
            return False
        if self.request_contains and self.request_contains.encode("utf-8") not in request.body:
            return False
        return True


class RecordedTransport:
    """Deterministic transport: matches each outbound request to the next recorded exchange."""

    def __init__(self, exchanges: List[RecordedExchange]) -> None:
        self._exchanges = list(exchanges)
        self._seen: List[HttpRequest] = []
        self._cursor = 0

    @property
    def seen_requests(self) -> List[HttpRequest]:
        return list(self._seen)

    def __call__(self, request: HttpRequest) -> HttpResponse:
        self._seen.append(request)
        if self._cursor >= len(self._exchanges):
            raise AssertionError(f"no recorded exchange for request {request.method} {request.url}")
        exchange = self._exchanges[self._cursor]
        if not exchange.matches(request):
            raise AssertionError(
                f"recorded exchange mismatch at index {self._cursor}: "
                f"expected {exchange.method} *{exchange.url_suffix}*, "
                f"got {request.method} {request.url}"
            )
        self._cursor += 1
        body = json.dumps(exchange.response).encode("utf-8")
        return HttpResponse(status=exchange.status, body=body)


def http_error_from_response(response: HttpResponse) -> HTTPError:
    return HTTPError(
        url="recorded://transport",
        code=response.status,
        msg="recorded transport error",
        hdrs=None,
        fp=None,
    )