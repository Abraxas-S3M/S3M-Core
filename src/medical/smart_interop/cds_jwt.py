"""CDS Hooks JWT validation (HS256) — fails closed when misconfigured."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict

from fastapi import HTTPException

from src.medical.smart_interop.config import cds_jwt_secret, load_smart_interop_config


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def validate_cds_jwt(token: str) -> Dict[str, Any]:
    """Validate Bearer JWT from CDS client per CDS Hooks authorization guidance."""
    cfg = load_smart_interop_config().get("cds_hooks", {}).get("jwt", {})
    alg = str(cfg.get("algorithm") or "HS256")
    if alg != "HS256":
        raise HTTPException(status_code=401, detail="cds_jwt_unsupported_algorithm")
    parts = (token or "").split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=401, detail="cds_jwt_malformed")
    header = json.loads(_b64url_decode(parts[0]))
    if header.get("alg") != "HS256":
        raise HTTPException(status_code=401, detail="cds_jwt_invalid_header")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    signature = _b64url_decode(parts[2])
    expected = hmac.new(cds_jwt_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=401, detail="cds_jwt_invalid_signature")
    claims = json.loads(_b64url_decode(parts[1]))
    now = int(time.time())
    exp = claims.get("exp")
    if exp is not None and int(exp) < now:
        raise HTTPException(status_code=401, detail="cds_jwt_expired")
    aud = claims.get("aud")
    expected_aud = cfg.get("audience")
    if expected_aud and aud != expected_aud:
        raise HTTPException(status_code=401, detail="cds_jwt_audience_mismatch")
    return claims


def mint_test_cds_jwt(*, subject: str = "cds-test-client", ttl_seconds: int = 300) -> str:
    """Synthetic JWT for unit tests only."""
    header = base64.urlsafe_b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).rstrip(b"=").decode()
    cfg = load_smart_interop_config().get("cds_hooks", {}).get("jwt", {})
    payload = {
        "sub": subject,
        "iss": cfg.get("issuer") or "smart-sandbox",
        "aud": cfg.get("audience") or "medx-cds-synthetic",
        "exp": int(time.time()) + ttl_seconds,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    signing_input = f"{header}.{body}".encode("ascii")
    sig = hmac.new(cds_jwt_secret().encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
    return f"{header}.{body}.{sig_b64}"
