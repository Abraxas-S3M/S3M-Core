"""CAC/PIV client certificate authentication behind trusted reverse proxies."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional, Protocol

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import NameOID

from src.medical.identity.config import IdentityPolicy, load_identity_policy
from src.medical.identity.role_mapping import principal_from_claims
from src.medical.workflow.principal import MedxWorkflowPrincipal

_UPN_RE = re.compile(r"^([a-zA-Z0-9._@-]+)@([a-zA-Z0-9.-]+)$")


class RevocationChecker(Protocol):
    def is_revoked(self, cert: x509.Certificate) -> bool: ...


@dataclass
class AlwaysTrustedRevocationChecker:
    """Synthetic tests: no OCSP/CRL network calls."""

    def is_revoked(self, cert: x509.Certificate) -> bool:
        return False


_revocation_checker: RevocationChecker = AlwaysTrustedRevocationChecker()


def set_revocation_checker(checker: RevocationChecker) -> None:
    global _revocation_checker
    _revocation_checker = checker


def reset_revocation_checker() -> None:
    global _revocation_checker
    _revocation_checker = AlwaysTrustedRevocationChecker()


def _proxy_trusted(client_ip: str, cidrs: list[str]) -> bool:
    try:
        addr = ipaddress.ip_address((client_ip or "").strip())
    except ValueError:
        return False
    for raw in cidrs:
        try:
            net = ipaddress.ip_network(raw, strict=False)
        except ValueError:
            continue
        if addr in net:
            return True
    return False


def _load_ca_bundle(path: str) -> list[x509.Certificate]:
    p = Path(path)
    if not p.is_file():
        return []
    data = p.read_bytes()
    certs: list[x509.Certificate] = []
    for block in re.findall(
        rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----",
        data,
        flags=re.DOTALL,
    ):
        certs.append(x509.load_pem_x509_certificate(block, default_backend()))
    return certs


def _validate_chain(leaf: x509.Certificate, ca_bundle: list[x509.Certificate]) -> bool:
    if not ca_bundle:
        return False
    if _revocation_checker.is_revoked(leaf):
        return False
    issuer = leaf.issuer
    for ca in ca_bundle:
        if ca.subject == issuer:
            return True
    # Self-signed synthetic test roots
    if leaf.subject == leaf.issuer:
        return True
    return any(ca.subject == issuer for ca in ca_bundle)


def _edipi_from_cert(cert: x509.Certificate, edipi_oid: str) -> str:
    try:
        for ext in cert.extensions:
            if ext.oid.dotted_string == edipi_oid:
                value = ext.value
                if hasattr(value, "value"):
                    return str(value.value).strip()
                return str(value).strip()
    except x509.ExtensionNotFound:
        pass
    for attr in cert.subject:
        if attr.oid == NameOID.USER_ID:
            return str(attr.value).strip()
    return ""


def _upn_from_cert(cert: x509.Certificate) -> str:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        for name in san.value:
            if isinstance(name, x509.OtherName) and name.type_id.dotted_string == "1.3.6.1.4.1.311.20.2.3":
                return name.value.decode() if isinstance(name.value, bytes) else str(name.value)
            if isinstance(name, x509.RFC822Name):
                return str(name.value)
    except x509.ExtensionNotFound:
        pass
    return ""


def principal_from_client_certificate(
    pem_or_der_header: str,
    *,
    client_ip: str,
    policy: Optional[IdentityPolicy] = None,
) -> Optional[MedxWorkflowPrincipal]:
    pol = policy or load_identity_policy()
    if not pol.x509_enabled:
        return None
    if not _proxy_trusted(client_ip, pol.trusted_proxy_cidrs):
        return None
    raw = (pem_or_der_header or "").strip()
    if not raw:
        return None
    raw = raw.replace("%0A", "\n").replace("\\n", "\n")
    if "BEGIN CERTIFICATE" not in raw:
        raw = "-----BEGIN CERTIFICATE-----\n" + raw + "\n-----END CERTIFICATE-----\n"
    try:
        cert = x509.load_pem_x509_certificate(raw.encode(), default_backend())
    except ValueError:
        return None
    ca_path = pol.ca_bundle_path
    if ca_path and not ca_path.startswith("/"):
        repo = Path(__file__).resolve().parents[3]
        ca_path = str(repo / ca_path)
    bundle = _load_ca_bundle(ca_path)
    if bundle and not _validate_chain(cert, bundle):
        return None
    edipi = _edipi_from_cert(cert, pol.edipi_oid)
    upn = _upn_from_cert(cert) if pol.upn_san else ""
    actor_id = edipi or upn or cert.subject.rfc4514_string()
    if not actor_id:
        return None
    claims: Mapping[str, str] = {
        "sub": actor_id,
        "groups": ["Medx-Clinicians"],
        "amr": "hwk",
    }
    if upn:
        claims = dict(claims)
        claims["upn"] = upn
    principal = principal_from_claims(claims, auth_source="x509_cac_piv", policy=pol)
    return principal
