"""Patient consent grant lifecycle — create, revoke, FHIR export, lifecycle sync."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical.access_lifecycle.consent_models import (
    CONSENT_TO_LIFECYCLE_PURPOSE,
    CONSENT_TO_SOURCE_CATEGORY,
    ConsentGrant,
    ConsentGrantStatus,
    ConsentGranteeType,
    consent_categories_list,
    consent_purposes_list,
)
from src.medical.access_lifecycle.consent_repository import MedxConsentGrantRepository
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.access_lifecycle.models import GrantKind, GrantStatus, MedxAccessGrantRevision
from src.medical.access_lifecycle.policy import load_access_lifecycle_policy
from src.medical.access_lifecycle.repository import MedxAccessGrantRepository


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MedxConsentService:
    def __init__(
        self,
        consent_repo: MedxConsentGrantRepository | None = None,
        access_repo: MedxAccessGrantRepository | None = None,
    ) -> None:
        self._consent = consent_repo or MedxConsentGrantRepository()
        self._access = access_repo or MedxAccessGrantRepository()

    def list_grants(self, patient_ref: str) -> List[Dict[str, Any]]:
        return [g.to_public_dict() for g in self._consent.list_patient_grants(patient_ref)]

    def list_access_log(self, patient_ref: str, *, limit: int = 50) -> List[Dict[str, Any]]:
        return [e.to_public_dict() for e in self._consent.list_access_log(patient_ref, limit=limit)]

    def create_grant(
        self,
        *,
        patient_ref: str,
        issuer_patient_actor_id: str,
        grantee_type: str,
        grantee_ref: str,
        categories: List[str],
        purposes: List[str],
        valid_from: Optional[str] = None,
        valid_to: Optional[str] = None,
        tenant_id: Optional[str] = None,
        site_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cats = consent_categories_list(categories)
        purs = consent_purposes_list(purposes)
        if not cats or not purs:
            raise ValueError("categories_and_purposes_required")
        grant_id = f"consent-{uuid4().hex[:12]}"
        now = _utc_now()
        grant = ConsentGrant(
            grant_id=grant_id,
            patient_ref=patient_ref,
            grantee_type=ConsentGranteeType(grantee_type),
            grantee_ref=grantee_ref.strip(),
            categories=cats,
            purposes=purs,
            valid_from=(valid_from or now),
            valid_to=valid_to,
            status=ConsentGrantStatus.ACTIVE,
            recorded_at=now,
            issuer_patient_actor_id=issuer_patient_actor_id,
        )
        self._consent.save_grant(grant)
        self._sync_lifecycle_grant(grant, tenant_id=tenant_id, site_id=site_id)
        from src.medical.platform_hooks import append_audit

        append_audit(
            "consent",
            "grant_created",
            {"grant_id": grant_id, "patient_ref": patient_ref, "grantee_ref": grantee_ref},
        )
        return grant.to_public_dict()

    def revoke_grant(
        self,
        *,
        grant_id: str,
        patient_ref: str,
        issuer_patient_actor_id: str,
    ) -> Dict[str, Any]:
        existing = self._consent.get_grant(grant_id)
        if existing is None or existing.patient_ref != patient_ref:
            raise KeyError("grant_not_found")
        now = _utc_now()
        revoked = ConsentGrant(
            grant_id=existing.grant_id,
            patient_ref=existing.patient_ref,
            grantee_type=existing.grantee_type,
            grantee_ref=existing.grantee_ref,
            categories=existing.categories,
            purposes=existing.purposes,
            valid_from=existing.valid_from,
            valid_to=existing.valid_to,
            status=ConsentGrantStatus.REVOKED,
            revoked_at=now,
            recorded_at=now,
            issuer_patient_actor_id=issuer_patient_actor_id,
        )
        self._consent.save_grant(revoked)
        self._revoke_lifecycle_grant(grant_id, issuer_actor_id=issuer_patient_actor_id)
        from src.medical.platform_hooks import append_audit

        append_audit(
            "consent",
            "grant_revoked",
            {"grant_id": grant_id, "patient_ref": patient_ref, "revoked_at": now},
        )
        return revoked.to_public_dict()

    def fhir_consent_export(self, grant_id: str) -> Dict[str, Any]:
        grant = self._consent.get_grant(grant_id)
        if grant is None:
            raise KeyError("grant_not_found")
        purposes = [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/v3-ActReason",
                        "code": p,
                    }
                ]
            }
            for p in sorted(grant.purposes)
        ]
        categories = [
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/consentcategorycodes",
                        "code": c,
                    }
                ]
            }
            for c in sorted(grant.categories)
        ]
        status = "active" if grant.status == ConsentGrantStatus.ACTIVE else "inactive"
        provision_type = "permit" if grant.status == ConsentGrantStatus.ACTIVE else "deny"
        return {
            "resourceType": "Consent",
            "id": grant.grant_id,
            "status": status,
            "scope": {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/consentscope",
                        "code": "patient-privacy",
                    }
                ]
            },
            "category": categories,
            "patient": {"reference": f"Patient/{grant.patient_ref}"},
            "dateTime": grant.recorded_at,
            "provision": {
                "type": provision_type,
                "period": {
                    "start": grant.valid_from,
                    "end": grant.valid_to,
                },
                "purpose": purposes,
                "actor": [
                    {
                        "role": {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/v3-RoleCode",
                                    "code": grant.grantee_type.value,
                                }
                            ]
                        },
                        "reference": {"reference": grant.grantee_ref},
                    }
                ],
                "class": categories,
            },
            "extension": [
                {
                    "url": "https://medx.abraxas.local/fhir/StructureDefinition/synthetic-label",
                    "valueString": "SYNTHETIC — not for clinical use",
                }
            ],
        }

    def _sync_lifecycle_grant(
        self,
        grant: ConsentGrant,
        *,
        tenant_id: Optional[str],
        site_id: Optional[str],
    ) -> None:
        policy = load_access_lifecycle_policy()
        site = policy.get("site") or {}
        tid = tenant_id or str(site.get("tenant_id") or "synthetic-tenant-a")
        sid = site_id or str(site.get("id") or "synthetic-site-riverdale")
        source_cats = frozenset(
            CONSENT_TO_SOURCE_CATEGORY.get(c, "clinical_documentation") for c in grant.categories
        )
        primary_purpose = sorted(grant.purposes)[0]
        lifecycle_purpose = CONSENT_TO_LIFECYCLE_PURPOSE.get(primary_purpose, "direct_patient_care")
        if self._access.latest_revision(grant.grant_id) is not None:
            return
        self._access.append_revision(
            MedxAccessGrantRevision(
                grant_id=grant.grant_id,
                revision=1,
                grant_kind=GrantKind.PATIENT_SHARING,
                tenant_id=tid,
                site_id=sid,
                subject_actor_id=grant.grantee_ref,
                patient_scope=frozenset({grant.patient_ref}),
                source_categories=source_cats,
                allowed_purpose=lifecycle_purpose,
                permitted_actions=frozenset({"read", "review"}),
                issuer_actor_id=grant.issuer_patient_actor_id or grant.patient_ref,
                effective_from=grant.valid_from,
                effective_until=grant.valid_to,
                status=GrantStatus.ACTIVE,
                decision_basis={
                    "basis": "patient_consent_grant",
                    "consent_grant_id": grant.grant_id,
                    "purposes": sorted(grant.purposes),
                    "categories": sorted(grant.categories),
                },
                recorded_at=grant.recorded_at,
            )
        )

    def _revoke_lifecycle_grant(self, grant_id: str, *, issuer_actor_id: str) -> None:
        head = self._access.latest_revision(grant_id)
        if head is None:
            return
        revised = MedxAccessGrantRevision(
            grant_id=head.grant_id,
            revision=head.revision + 1,
            grant_kind=head.grant_kind,
            tenant_id=head.tenant_id,
            site_id=head.site_id,
            subject_actor_id=head.subject_actor_id,
            patient_scope=head.patient_scope,
            source_categories=head.source_categories,
            allowed_purpose=head.allowed_purpose,
            permitted_actions=frozenset(),
            issuer_actor_id=issuer_actor_id,
            effective_from=_utc_now(),
            effective_until=head.effective_until,
            status=GrantStatus.REVOKED,
            decision_basis={**head.decision_basis, "basis": "patient_consent_revoked"},
            recorded_at=_utc_now(),
            supersedes_revision=head.revision,
        )
        self._access.append_revision(revised)


@lru_cache(maxsize=1)
def get_medx_consent_service() -> MedxConsentService:
    return MedxConsentService()


def reset_medx_consent_service() -> None:
    get_medx_consent_service.cache_clear()
    reset_access_lifecycle_cache()
