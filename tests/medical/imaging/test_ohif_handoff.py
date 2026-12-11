"""OHIF viewer URL scoping and short-lived token validation (MX-25)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from src.medical.imaging.ohif_handoff import (
    OhifHandoffConfig,
    build_ohif_viewer_url,
    issue_viewer_handoff_token,
    verify_viewer_handoff_token,
)

_VIEWER_TEST_HMAC_KEY = "unit-test-viewer-hmac-key"
_STUDY_A = "1.2.840.113619.2.55.3.604688776.237.1279126888.100"
_STUDY_B = "1.2.840.113619.2.55.3.604688776.237.1279126888.101"


def test_viewer_url_scopes_single_study_uid() -> None:
    cfg = OhifHandoffConfig(viewer_base_url="http://ohif.local", viewer_path="/viewer")
    token = issue_viewer_handoff_token(
        study_instance_uid=_STUDY_A,
        actor_id="care-team-radiologist",
        ttl_seconds=120,
        now=1_700_000_000,
        secret=_VIEWER_TEST_HMAC_KEY,
    )
    url = build_ohif_viewer_url(cfg, study_instance_uid=_STUDY_A, token=token.token)
    qs = parse_qs(urlparse(url).query)
    assert qs["StudyInstanceUIDs"] == [_STUDY_A]
    assert qs["token"] == [token.token]
    assert url.startswith("http://ohif.local/viewer?")


def test_token_verification_fails_for_wrong_study_scope() -> None:
    token = issue_viewer_handoff_token(
        study_instance_uid=_STUDY_A,
        actor_id="care-team-radiologist",
        ttl_seconds=600,
        now=1_700_000_000,
        secret=_VIEWER_TEST_HMAC_KEY,
    )
    assert verify_viewer_handoff_token(
        token.token, study_instance_uid=_STUDY_A, now=1_700_000_100, secret=_VIEWER_TEST_HMAC_KEY
    )
    assert not verify_viewer_handoff_token(
        token.token, study_instance_uid=_STUDY_B, now=1_700_000_100, secret=_VIEWER_TEST_HMAC_KEY
    )


def test_token_expiry_fail_closed() -> None:
    token = issue_viewer_handoff_token(
        study_instance_uid=_STUDY_A,
        actor_id="care-team-radiologist",
        ttl_seconds=60,
        now=1_700_000_000,
        secret=_VIEWER_TEST_HMAC_KEY,
    )
    assert not verify_viewer_handoff_token(
        token.token, study_instance_uid=_STUDY_A, now=1_700_000_500, secret=_VIEWER_TEST_HMAC_KEY
    )
