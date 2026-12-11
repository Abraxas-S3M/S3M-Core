"""SMART App Launch (EHR + standalone) with PKCE — server-side token custody."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional
from urllib.parse import urlencode

from fastapi import HTTPException

from src.medical.platform_hooks import append_audit
from src.medical.smart_interop.config import load_smart_interop_config
from src.medical.smart_interop.oauth import HttpTransport, exchange_authorization_code, recorded_sandbox_transport
from src.medical.smart_interop.pkce import code_challenge_s256
from src.medical.smart_interop.store import SmartInteropStore


class SmartLaunchService:
    def __init__(self, store: Optional[SmartInteropStore] = None) -> None:
        self._store = store or SmartInteropStore()
        self._cfg = load_smart_interop_config()

    def _smart_cfg(self) -> Dict[str, Any]:
        return dict(self._cfg.get("smart") or {})

    def begin_launch(
        self,
        *,
        redirect_uri: str,
        launch_mode: str,
        code_verifier: str,
        iss: Optional[str] = None,
        smart_launch: Optional[str] = None,
        base_authorize_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create PKCE session and return authorize URL for browser redirect."""
        if launch_mode not in ("ehr", "standalone"):
            raise HTTPException(status_code=400, detail="invalid_smart_launch_mode")
        smart = self._smart_cfg()
        verifier = (code_verifier or "").strip()
        if len(verifier) < 43:
            raise HTTPException(status_code=400, detail="invalid_code_verifier")
        challenge = code_challenge_s256(verifier)
        scopes = smart.get("scopes_ehr") if launch_mode == "ehr" else smart.get("scopes_standalone")
        ttl = int(smart.get("authorization_code_ttl_seconds") or 120)
        state = self._store.create_pkce_session(
            code_verifier=verifier,
            code_challenge=challenge,
            redirect_uri=redirect_uri,
            launch_mode=launch_mode,
            scopes=str(scopes),
            iss=iss or smart.get("sandbox_iss"),
            smart_launch=smart_launch,
            ttl_seconds=ttl,
        )
        authorize_base = base_authorize_url or smart.get("sandbox_authorize_url") or ""
        params = {
            "response_type": "code",
            "client_id": smart.get("client_id"),
            "redirect_uri": redirect_uri,
            "scope": scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": smart.get("pkce_method") or "S256",
            "aud": iss or smart.get("sandbox_iss"),
        }
        if launch_mode == "ehr" and smart_launch:
            params["launch"] = smart_launch
        if not authorize_base:
            # Synthetic internal authorize for local demo when external URL unavailable.
            authorize_url = f"/api/medical/smart/authorize?{urlencode({k: v for k, v in params.items() if v})}"
        else:
            authorize_url = f"{authorize_base}?{urlencode({k: v for k, v in params.items() if v})}"
        append_audit(
            "smart_interop",
            "smart_launch_begin",
            {"launch_mode": launch_mode, "state": state, "redirect_uri": redirect_uri},
        )
        return {
            "state": state,
            "code_challenge": challenge,
            "authorize_url": authorize_url,
            "synthetic_label": self._cfg.get("synthetic_label"),
            "draft_notice": self._cfg.get("draft_notice"),
        }

    def complete_sandbox_authorize(
        self,
        *,
        state: str,
        patient_fhir_id: str = "Patient/synthetic-smart-01",
        fhir_user: str = "Practitioner/synthetic-clinician",
    ) -> Dict[str, str]:
        """Synthetic authorization endpoint for SMART sandbox replay (issues auth code)."""
        session = self._store.get_pkce_session(state)
        if session is None:
            raise HTTPException(status_code=400, detail="invalid_or_expired_pkce_state")
        smart = self._smart_cfg()
        code = self._store.issue_auth_code(
            state=state,
            patient_fhir_id=patient_fhir_id,
            fhir_user=fhir_user,
            ttl_seconds=int(smart.get("authorization_code_ttl_seconds") or 120),
        )
        return {"code": code, "state": state}

    def exchange_code(
        self,
        *,
        code: str,
        code_verifier: str,
        transport: Optional[HttpTransport] = None,
    ) -> Dict[str, Any]:
        meta = self._store.exchange_auth_code(code, code_verifier=code_verifier)
        if meta is None:
            raise HTTPException(status_code=400, detail="invalid_auth_code_or_verifier")
        smart = self._smart_cfg()
        token_url = str(smart.get("sandbox_token_url") or "")
        tok_transport = transport or recorded_sandbox_transport()
        token_response = exchange_authorization_code(
            token_url=token_url,
            code=code,
            redirect_uri=meta["redirect_uri"],
            client_id=str(smart.get("client_id")),
            code_verifier=code_verifier,
            transport=tok_transport,
        )
        session_key = meta["state"]
        token_id = self._store.store_tokens(
            session_key=session_key,
            access_token=str(token_response["access_token"]),
            meta={
                "patient": token_response.get("patient") or meta.get("patient_fhir_id"),
                "scope": token_response.get("scope"),
                "fhir_user": meta.get("fhir_user"),
                "launch_mode": meta.get("launch_mode"),
                "iss": meta.get("iss"),
            },
            ttl_seconds=int(smart.get("access_token_ttl_seconds") or 3600),
        )
        self._store.consume_pkce_session(session_key)
        append_audit("smart_interop", "smart_token_exchanged", {"token_id": token_id, "session_key": session_key})
        redacted = {
            "token_id": token_id,
            "patient": token_response.get("patient") or meta.get("patient_fhir_id"),
            "scope": token_response.get("scope"),
            "expires_in": token_response.get("expires_in"),
            "draft_notice": self._cfg.get("draft_notice"),
            "synthetic_label": self._cfg.get("synthetic_label"),
        }
        return redacted

    def session_summary(self, *, state: str) -> Dict[str, Any]:
        vault = self._store.get_tokens_by_session(state)
        if vault is None:
            raise HTTPException(status_code=404, detail="smart_session_not_found")
        return {"token_id": vault["token_id"], "meta": vault["meta"], "draft_notice": self._cfg.get("draft_notice")}


@lru_cache(maxsize=1)
def get_smart_launch_service() -> SmartLaunchService:
    return SmartLaunchService()
