"""OIDC relying party — authorization code + PKCE with JWKS validation (no browser token storage)."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Protocol
from urllib.parse import urlencode

import jwt
from jwt import PyJWKClient

from src.medical.identity.config import IdentityPolicy, load_identity_policy
from src.medical.identity.mfa import mfa_satisfied_from_claims
from src.medical.identity.role_mapping import principal_from_claims
from src.medical.identity.store import IdentityStore, get_identity_store
from src.medical.workflow.principal import MedxWorkflowPrincipal

_DEFAULT_CLOCK_SKEW = 60


class OidcHttpClient(Protocol):
    def get_json(self, url: str) -> Dict[str, Any]: ...


@dataclass
class _DiscoveryDoc:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    issuer: str


@dataclass
class OidcLoginStart:
    authorization_url: str
    state: str


class InMemoryOidcDiscovery:
    """Test double: fixed discovery document without outbound HTTP."""

    def __init__(self, doc: Mapping[str, Any]) -> None:
        self._doc = dict(doc)

    def discover(self, issuer: str) -> _DiscoveryDoc:
        return _DiscoveryDoc(
            authorization_endpoint=str(self._doc["authorization_endpoint"]),
            token_endpoint=str(self._doc["token_endpoint"]),
            jwks_uri=str(self._doc["jwks_uri"]),
            issuer=str(self._doc.get("issuer") or issuer),
        )


class _JwksCache:
    def __init__(self) -> None:
        self._clients: Dict[str, PyJWKClient] = {}

    def client_for(self, jwks_uri: str) -> PyJWKClient:
        if jwks_uri not in self._clients:
            self._clients[jwks_uri] = PyJWKClient(jwks_uri)
        return self._clients[jwks_uri]


_JWKS = _JwksCache()
_discovery_override: Optional[InMemoryOidcDiscovery] = None
_http_client_override: Optional[OidcHttpClient] = None
_jwks_key_override: Optional[Any] = None


def set_oidc_test_discovery(doc: Mapping[str, Any]) -> None:
    global _discovery_override
    _discovery_override = InMemoryOidcDiscovery(doc)


def set_oidc_test_http(client: Optional[OidcHttpClient]) -> None:
    global _http_client_override
    _http_client_override = client


def set_oidc_test_signing_key(key: Any) -> None:
    global _jwks_key_override
    _jwks_key_override = key


def reset_oidc_test_hooks() -> None:
    global _discovery_override, _http_client_override, _jwks_key_override
    _discovery_override = None
    _http_client_override = None
    _jwks_key_override = None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _pkce_verifier() -> str:
    return _b64url(secrets.token_bytes(32))


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return _b64url(digest)


def _discover(issuer: str) -> _DiscoveryDoc:
    if _discovery_override is not None:
        return _discovery_override.discover(issuer)
    if _http_client_override is None:
        raise RuntimeError("OIDC discovery requires configured HTTP client or test discovery")
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    doc = _http_client_override.get_json(url)
    return _DiscoveryDoc(
        authorization_endpoint=str(doc["authorization_endpoint"]),
        token_endpoint=str(doc["token_endpoint"]),
        jwks_uri=str(doc["jwks_uri"]),
        issuer=str(doc.get("issuer") or issuer),
    )


class OidcRelyingParty:
    def __init__(
        self,
        *,
        policy: Optional[IdentityPolicy] = None,
        store: Optional[IdentityStore] = None,
        public_base_url: str = "",
    ) -> None:
        self._policy = policy or load_identity_policy()
        self._store = store or get_identity_store()
        self._public_base = (public_base_url or "").rstrip("/")

    def start_login(self) -> OidcLoginStart:
        if not self._policy.oidc_enabled:
            raise ValueError("oidc_disabled")
        disc = _discover(self._policy.oidc_issuer)
        state = secrets.token_urlsafe(24)
        nonce = secrets.token_urlsafe(24)
        verifier = _pkce_verifier()
        self._store.save_pkce_state(state, verifier, nonce)
        redirect_uri = self._public_base + self._policy.oidc_redirect_path
        params = {
            "client_id": self._policy.oidc_client_id,
            "response_type": "code",
            "scope": " ".join(self._policy.oidc_scopes),
            "redirect_uri": redirect_uri,
            "state": state,
            "nonce": nonce,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        url = disc.authorization_endpoint + "?" + urlencode(params)
        return OidcLoginStart(authorization_url=url, state=state)

    def complete_login(
        self,
        *,
        code: str,
        state: str,
        token_response: Optional[Mapping[str, Any]] = None,
    ) -> tuple[MedxWorkflowPrincipal, str]:
        pkce = self._store.pop_pkce_state(state)
        if pkce is None:
            raise ValueError("invalid_oidc_state")
        verifier, nonce = pkce
        disc = _discover(self._policy.oidc_issuer)
        redirect_uri = self._public_base + self._policy.oidc_redirect_path
        if token_response is None:
            if _http_client_override is None:
                raise RuntimeError("OIDC token exchange requires HTTP client or injected token_response")
            token_response = _exchange_code(
                disc,
                code=code,
                redirect_uri=redirect_uri,
                client_id=self._policy.oidc_client_id,
                client_secret=self._policy.oidc_client_secret(),
                code_verifier=verifier,
            )
        id_token = str(token_response.get("id_token") or "")
        claims = validate_id_token(
            id_token,
            issuer=disc.issuer,
            audience=self._policy.oidc_client_id,
            nonce=nonce,
            jwks_uri=disc.jwks_uri,
        )
        principal = principal_from_claims(claims, auth_source="oidc", policy=self._policy)
        if principal is None:
            raise ValueError("oidc_role_mapping_denied")
        mfa_ok = mfa_satisfied_from_claims(claims, policy=self._policy)
        session = self._store.create_session(
            auth_source="oidc",
            subject=str(claims.get("sub") or principal.actor_id),
            tenant_id=principal.tenant_id,
            actor_id=principal.actor_id,
            claims=dict(claims),
            mfa_satisfied=mfa_ok,
            idle_minutes=self._policy.idle_timeout_minutes,
            absolute_hours=self._policy.absolute_timeout_hours,
        )
        return principal, session.session_id


def _exchange_code(
    disc: _DiscoveryDoc,
    *,
    code: str,
    redirect_uri: str,
    client_id: str,
    client_secret: str,
    code_verifier: str,
) -> Dict[str, Any]:
    assert _http_client_override is not None
    body = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": code_verifier,
    }
    if client_secret:
        body["client_secret"] = client_secret
    if hasattr(_http_client_override, "post_form"):
        return _http_client_override.post_form(disc.token_endpoint, body)  # type: ignore[attr-defined]
    raise RuntimeError("HTTP client missing post_form")


def validate_id_token(
    token: str,
    *,
    issuer: str,
    audience: str,
    nonce: str,
    jwks_uri: str,
    clock_skew: int = _DEFAULT_CLOCK_SKEW,
) -> Dict[str, Any]:
    if not token:
        raise ValueError("missing_id_token")
    if _jwks_key_override is not None:
        key = _jwks_key_override
    else:
        key = _JWKS.client_for(jwks_uri).get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256", "RS384", "RS512", "ES256", "EdDSA"],
        audience=audience,
        issuer=issuer,
        leeway=clock_skew,
        options={"require": ["exp", "iss", "aud", "sub"]},
    )
    token_nonce = str(claims.get("nonce") or "")
    if nonce and token_nonce and token_nonce != nonce:
        raise ValueError("oidc_nonce_mismatch")
    if int(claims.get("exp", 0)) < int(time.time()) - clock_skew:
        raise ValueError("oidc_expired")
    return dict(claims)
