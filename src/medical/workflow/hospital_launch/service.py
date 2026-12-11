"""Hospital EHR launch orchestration — validates mapping, grants, and session restore."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional

from fastapi import HTTPException

from src.medical.workflow.hospital_launch.audit import redact_for_audit
from src.medical.workflow.hospital_launch.config import (
    ehr_launch_settings,
    load_encounters,
    load_idp_users,
    lookup_patient_mapping,
    load_clinician_grants,
    resolve_issuer,
)
from src.medical.workflow.hospital_launch.constants import DEFAULT_FHIR_ISS, SYNTHETIC_LABEL
from src.medical.workflow.hospital_launch.models import VerifiedLaunchContext
from src.medical.workflow.hospital_launch.principal import principal_from_launch_context
from src.medical.workflow.hospital_launch.store import HospitalLaunchStore
from src.medical.smart_interop.config import load_smart_interop_config

_TRUSTED_SOURCE = "urn:medx:fixture:hospital-sim-local-01"


class HospitalLaunchService:
    def __init__(self, store: Optional[HospitalLaunchStore] = None) -> None:
        self._store = store or HospitalLaunchStore()

    def establish_idp_session(self, clinician_id: str) -> str:
        return self._store.create_idp_session(clinician_id)

    def resolve_idp_session(self, idp_session_id: str) -> Optional[str]:
        return self._store.resolve_idp_session(idp_session_id)

    def verify_idp_credentials(self, *, username: str, password: str) -> str:
        users = load_idp_users()
        row = users.get((username or "").strip())
        if not isinstance(row, dict):
            raise HTTPException(status_code=401, detail="invalid_hospital_idp_credentials")
        expected = str(row.get("password") or "")
        if not expected or not (password or "").strip() == expected:
            raise HTTPException(status_code=401, detail="invalid_hospital_idp_credentials")
        grants = load_clinician_grants().get(username)
        if grants is None or grants.revoked:
            raise HTTPException(status_code=403, detail="clinician_access_revoked")
        return username

    def create_ehr_launch(
        self,
        *,
        iss: str,
        encounter_id: str,
        clinician_id: str,
    ) -> Dict[str, Any]:
        """EHR step: mint opaque SMART `launch` handle after server validates encounter context."""
        issuer = resolve_issuer(iss or DEFAULT_FHIR_ISS)
        if issuer is None:
            raise HTTPException(status_code=400, detail="unknown_fhir_issuer")
        site_id = str(issuer.get("default_site_id") or "")
        tenant_id = str(issuer.get("tenant_id") or "")
        encounter = load_encounters().get((encounter_id or "").strip())
        if encounter is None:
            raise HTTPException(status_code=404, detail="unknown_encounter_context")
        if encounter.site_id != site_id:
            raise HTTPException(status_code=403, detail="encounter_site_mismatch")

        grants = load_clinician_grants().get(clinician_id)
        if grants is None or grants.revoked:
            raise HTTPException(status_code=403, detail="clinician_access_revoked")
        if site_id not in grants.site_ids:
            raise HTTPException(status_code=403, detail="clinician_site_denied")

        mapping = lookup_patient_mapping(
            site_id=site_id,
            trusted_source_id=_TRUSTED_SOURCE,
            upstream_patient_id=encounter.patient_upstream_id,
        )
        if mapping is None:
            raise HTTPException(status_code=403, detail="unverified_source_patient_mapping")
        if mapping.patient_id not in grants.patient_grants:
            raise HTTPException(status_code=403, detail="patient_not_granted")

        ctx = VerifiedLaunchContext(
            launch_id="",
            iss=(iss or DEFAULT_FHIR_ISS).strip(),
            site_id=site_id,
            tenant_id=tenant_id or mapping.tenant_id,
            trusted_source_id=_TRUSTED_SOURCE,
            clinician_id=clinician_id,
            patient_upstream_id=encounter.patient_upstream_id,
            patient_id=mapping.patient_id,
            mapping_id=mapping.mapping_id,
            encounter_id=encounter.encounter_id,
            encounter_display=encounter.display,
            unresolved_finding_id=encounter.default_unresolved_finding_id,
            amended_report_upstream_id=encounter.amended_report_upstream_id,
        )
        settings = ehr_launch_settings()
        launch_id = self._store.create_pending_launch(
            ctx, ttl_seconds=int(settings.get("launch_ttl_seconds") or 120)
        )
        ctx = VerifiedLaunchContext(**{**ctx.__dict__, "launch_id": launch_id})
        workbench = str(settings.get("workbench_launch_path") or "/medx-hospital-workbench/launch/callback")
        return redact_for_audit(
            {
                "synthetic_label": SYNTHETIC_LABEL,
                "iss": ctx.iss,
                "launch": launch_id,
                "smart_scopes": str(
                    (load_smart_interop_config().get("smart") or {}).get("scopes_ehr")
                    or "launch patient/*.rs user/*.rs openid fhirUser"
                ).split(),
                "smart_pkce": True,
                "workbench_launch_url": f"{workbench}?iss={ctx.iss}&launch={launch_id}",
                "encounter_id": ctx.encounter_id,
                "patient_id": ctx.patient_id,
                "site_id": ctx.site_id,
            }
        )

    def authorize_launch(
        self,
        *,
        launch_id: str,
        clinician_id: str,
        requested_scopes: Optional[str] = None,
    ) -> Dict[str, str]:
        """Simulated SMART authorization — returns one-time code, not an access token in the URL."""
        smart_scopes = str(
            (load_smart_interop_config().get("smart") or {}).get("scopes_ehr") or ""
        ).split()
        if requested_scopes:
            requested = {s for s in requested_scopes.replace(",", " ").split() if s}
            if not requested.issubset(set(smart_scopes)):
                raise HTTPException(status_code=400, detail="unsupported_smart_scope")
        ctx = self._store.get_pending_launch(launch_id)
        if ctx is None:
            raise HTTPException(status_code=400, detail="invalid_or_expired_launch")
        if ctx.clinician_id and ctx.clinician_id != clinician_id:
            raise HTTPException(status_code=403, detail="launch_clinician_mismatch")
        if not ctx.clinician_id:
            ctx = VerifiedLaunchContext(**{**ctx.__dict__, "clinician_id": clinician_id})
        grants = load_clinician_grants().get(clinician_id)
        if grants is None or grants.revoked:
            raise HTTPException(status_code=403, detail="clinician_access_revoked")
        settings = ehr_launch_settings()
        code = self._store.issue_authorization_code(
            launch_id=launch_id,
            clinician_id=clinician_id,
            ttl_seconds=int(settings.get("authorization_code_ttl_seconds") or 60),
        )
        return {"authorization_code": code}

    def exchange_code_for_session(self, *, code: str) -> tuple[str, str, VerifiedLaunchContext]:
        meta = self._store.exchange_code(code)
        if meta is None:
            raise HTTPException(status_code=400, detail="invalid_or_replayed_authorization_code")
        ctx = self._store.get_pending_launch(meta["launch_id"])
        if ctx is None:
            raise HTTPException(status_code=400, detail="launch_context_missing")
        self._store.consume_pending_launch(meta["launch_id"])
        try:
            principal_from_launch_context(ctx)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        settings = ehr_launch_settings()
        session_id, expires = self._store.create_session(
            ctx=ctx, session_ttl_seconds=int(settings.get("session_ttl_seconds") or 28800)
        )
        return session_id, expires, ctx

    def session_context(self, session_id: str) -> Dict[str, Any]:
        row = self._store.get_session(session_id)
        if row is None:
            raise HTTPException(status_code=401, detail="hospital_session_expired")
        ctx, expires_at = row
        principal = principal_from_launch_context(ctx)
        payload = {
            "synthetic_label": SYNTHETIC_LABEL,
            "session_scope": "hospital_workbench",
            "expires_at": expires_at,
            "site_id": ctx.site_id,
            "encounter_id": ctx.encounter_id,
            "encounter_display": ctx.encounter_display,
            "patient_id": ctx.patient_id,
            "patient_upstream_id": ctx.patient_upstream_id,
            "mapping_id": ctx.mapping_id,
            "unresolved_finding_id": ctx.unresolved_finding_id,
            "amended_report_upstream_id": ctx.amended_report_upstream_id,
            "clinician_id": ctx.clinician_id,
            "principal": principal.to_public_dict(),
            "return_to_ehr_url": "/medx-hospital-ehr/",
        }
        return redact_for_audit(payload)

    def switch_encounter(
        self, session_id: str, *, encounter_id: str, ignore_patient_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """Deliberate in-workbench context switch — browser patient hints are ignored."""
        del ignore_patient_id
        row = self._store.get_session(session_id)
        if row is None:
            raise HTTPException(status_code=401, detail="hospital_session_expired")
        ctx, _ = row
        encounter = load_encounters().get((encounter_id or "").strip())
        if encounter is None:
            raise HTTPException(status_code=404, detail="unknown_encounter_context")
        if encounter.site_id != ctx.site_id:
            raise HTTPException(status_code=403, detail="encounter_outside_active_site")
        mapping = lookup_patient_mapping(
            site_id=ctx.site_id,
            trusted_source_id=_TRUSTED_SOURCE,
            upstream_patient_id=encounter.patient_upstream_id,
        )
        if mapping is None:
            raise HTTPException(status_code=403, detail="unverified_source_patient_mapping")
        grants = load_clinician_grants().get(ctx.clinician_id)
        if grants is None or grants.revoked or mapping.patient_id not in grants.patient_grants:
            raise HTTPException(status_code=403, detail="patient_not_granted")
        new_ctx = VerifiedLaunchContext(
            launch_id=ctx.launch_id,
            iss=ctx.iss,
            site_id=ctx.site_id,
            tenant_id=ctx.tenant_id,
            trusted_source_id=ctx.trusted_source_id,
            clinician_id=ctx.clinician_id,
            patient_upstream_id=encounter.patient_upstream_id,
            patient_id=mapping.patient_id,
            mapping_id=mapping.mapping_id,
            encounter_id=encounter.encounter_id,
            encounter_display=encounter.display,
            unresolved_finding_id=encounter.default_unresolved_finding_id,
            amended_report_upstream_id=encounter.amended_report_upstream_id,
        )
        if not self._store.update_session_context(session_id, new_ctx):
            raise HTTPException(status_code=409, detail="session_update_failed")
        return self.session_context(session_id)

    def resolve_principal(self, session_id: str):
        row = self._store.get_session(session_id)
        if row is None:
            raise HTTPException(status_code=401, detail="hospital_session_expired")
        ctx, _ = row
        try:
            return principal_from_launch_context(ctx), ctx
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc


@lru_cache(maxsize=1)
def get_hospital_launch_service() -> HospitalLaunchService:
    return HospitalLaunchService()
