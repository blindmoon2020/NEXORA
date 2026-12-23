from __future__ import annotations

from datetime import datetime, timezone

import pytest

from nexora.storage.backup_provider import BackupStorageError
from nexora.storage.r2_control_plane import (
    CloudflareR2ControlPlaneClient,
    R2BucketLockPolicyVerifier,
    R2ControlPlaneTransport,
)


ACCOUNT = "0123456789abcdef0123456789abcdef"
BUCKET = "nexora-backups"
TOKEN = "test-token-never-real"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
KEY = "nexora/backups/tenant-a/backup-001.nxenc"


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get_json(self, url, *, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def build_verifier(rules, *, prefix="nexora/backups/"):
    transport = FakeTransport({"success": True, "result": {"rules": rules}})
    client = CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT,
        bucket=BUCKET,
        api_token=TOKEN,
        transport=transport,
    )
    return R2BucketLockPolicyVerifier(client, required_prefix=prefix), transport



def test_default_transport_uses_fixed_https_host_and_get_only(monkeypatch):
    import json
    import nexora.storage.r2_control_plane as module

    calls = []

    class FakeResponse:
        status = 200

        def read(self, size):
            return json.dumps({"success": True, "result": {"rules": []}}).encode()

    class FakeConnection:
        def __init__(self, host, *, timeout, context):
            calls.append(("connect", host, timeout, context.verify_mode))

        def request(self, method, path, *, headers):
            calls.append(("request", method, path, dict(headers)))

        def getresponse(self):
            return FakeResponse()

        def close(self):
            calls.append(("close",))

    monkeypatch.setattr(module.http.client, "HTTPSConnection", FakeConnection)
    result = R2ControlPlaneTransport().get_json(
        f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/r2/buckets/{BUCKET}/lock",
        headers={"Authorization": "Bearer synthetic"},
        timeout=4.0,
    )

    assert result["success"] is True
    assert calls[0][1] == "api.cloudflare.com"
    assert calls[0][2] == 4.0
    assert calls[1][1] == "GET"
    assert calls[1][2] == f"/client/v4/accounts/{ACCOUNT}/r2/buckets/{BUCKET}/lock"
    assert calls[-1] == ("close",)


def test_default_transport_rejects_non_cloudflare_or_non_https_urls():
    transport = R2ControlPlaneTransport()
    for url in (
        "http://api.cloudflare.com/client/v4/accounts/x",
        "https://evil.example/client/v4/accounts/x",
        "https://user:pass@api.cloudflare.com/client/v4/accounts/x",
        "https://api.cloudflare.com/client/v4/accounts/x?token=secret",
        f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/../../r2/buckets/{BUCKET}/lock",
    ):
        with pytest.raises(BackupStorageError):
            transport.get_json(url, headers={}, timeout=1.0)



def test_eu_jurisdiction_is_sent_as_an_explicit_header():
    transport = FakeTransport({"success": True, "result": {"rules": []}})
    CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT,
        bucket=BUCKET,
        api_token=TOKEN,
        transport=transport,
        jurisdiction="eu",
    ).get_bucket_lock_rules()

    assert transport.calls[0][1]["cf-r2-jurisdiction"] == "eu"


def test_rule_prefix_must_end_at_path_boundary():
    verifier, _ = build_verifier([
        {
            "id": "partial-tenant-prefix",
            "enabled": True,
            "prefix": "nexora/backups/tenant-a",
            "condition": {"type": "Indefinite"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=60, now=NOW
        )


def test_64_character_bucket_name_is_accepted():
    name = "a" + ("b" * 62) + "c"
    assert len(name) == 64
    CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT,
        bucket=name,
        api_token=TOKEN,
        transport=FakeTransport({"success": True, "result": {"rules": []}}),
    )



def test_tenant_bound_verifier_rejects_another_tenant_before_api_call():
    verifier, transport = build_verifier(
        [
            {
                "id": "all-backups",
                "enabled": True,
                "prefix": "",
                "condition": {"type": "Indefinite"},
            }
        ],
        prefix="nexora/backups/tenant-a/",
    )

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key="nexora/backups/tenant-b/backup-001.nxenc",
            retention_seconds=60,
            now=NOW,
        )
    assert transport.calls == []


def test_control_plane_client_exposes_no_policy_mutation_methods():
    client = CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT,
        bucket=BUCKET,
        api_token=TOKEN,
        transport=FakeTransport({"success": True, "result": {"rules": []}}),
    )

    assert not hasattr(client, "put_bucket_lock_rules")
    assert not hasattr(client, "delete_bucket_lock_rules")


def test_age_rule_covers_tenant_object_and_returns_policy_digest():
    verifier, transport = build_verifier([
        {
            "id": "nexora-backups-90d",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Age", "maxAgeSeconds": 90 * 86400},
        }
    ])

    evidence = verifier.verify_object_retention(
        object_key=KEY, retention_seconds=30 * 86400, now=NOW,
        object_created_at=NOW - __import__("datetime").timedelta(days=20),
    )

    assert evidence.bucket == BUCKET
    assert evidence.object_key == KEY
    assert evidence.matched_rule_ids == ("nexora-backups-90d",)
    assert len(evidence.policy_sha256) == 64
    assert evidence.indefinite is False
    assert evidence.conservative_retention_until == NOW + __import__("datetime").timedelta(days=70)
    assert len(transport.calls) == 1
    url, headers, timeout = transport.calls[0]
    assert url == f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/r2/buckets/{BUCKET}/lock"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert timeout == 5.0




def test_age_rule_with_insufficient_remaining_retention_fails_closed():
    verifier, _ = build_verifier([
        {
            "id": "nexora-backups-90d",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Age", "maxAgeSeconds": 90 * 86400},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=30 * 86400, now=NOW,
            object_created_at=NOW - __import__("datetime").timedelta(days=80),
        )


def test_age_rule_cannot_establish_absolute_retention_without_object_creation_time():
    verifier, _ = build_verifier([
        {
            "id": "nexora-backups-90d",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Age", "maxAgeSeconds": 90 * 86400},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=30 * 86400, now=NOW
        )


def test_indefinite_rule_is_accepted():
    verifier, _ = build_verifier([
        {
            "id": "nexora-forever",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Indefinite"},
        }
    ])

    evidence = verifier.verify_object_retention(
        object_key=KEY, retention_seconds=365 * 86400, now=NOW
    )

    assert evidence.indefinite is True
    assert evidence.conservative_retention_until is None


def test_date_rule_is_accepted_only_when_it_covers_requested_horizon():
    verifier, _ = build_verifier([
        {
            "id": "fixed-date",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Date", "date": "2027-12-22T12:00:00Z"},
        }
    ])

    evidence = verifier.verify_object_retention(
        object_key=KEY, retention_seconds=365 * 86400, now=NOW,
        object_created_at=NOW
    )

    assert evidence.matched_rule_ids == ("fixed-date",)




def test_date_rule_must_cover_requested_horizon_from_observation_time():
    verifier, _ = build_verifier([
        {
            "id": "fixed-date-too-short-from-now",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Date", "date": "2027-06-01T00:00:00Z"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=365 * 86400, now=NOW,
            object_created_at=NOW - __import__("datetime").timedelta(days=300),
        )


def test_date_rule_cannot_authorize_pre_upload_without_object_creation_time():
    verifier, _ = build_verifier([
        {
            "id": "fixed-date",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Date", "date": "2027-12-22T12:00:00Z"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=30 * 86400, now=NOW
        )


def test_date_rule_that_expires_too_early_fails_closed():
    verifier, _ = build_verifier([
        {
            "id": "short-date",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Date", "date": "2026-12-23T12:00:00Z"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=30 * 86400, now=NOW
        )


def test_insufficient_age_rule_fails_closed():
    verifier, _ = build_verifier([
        {
            "id": "too-short",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Age", "maxAgeSeconds": 10},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=11, now=NOW
        )


def test_disabled_rule_does_not_authorize_retention():
    verifier, _ = build_verifier([
        {
            "id": "disabled",
            "enabled": False,
            "prefix": "nexora/backups/",
            "condition": {"type": "Indefinite"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=60, now=NOW
        )


def test_other_tenant_prefix_does_not_authorize_object():
    verifier, _ = build_verifier([
        {
            "id": "tenant-b-only",
            "enabled": True,
            "prefix": "nexora/backups/tenant-b/",
            "condition": {"type": "Indefinite"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=60, now=NOW
        )


def test_object_outside_configured_prefix_is_rejected_before_api_call():
    verifier, transport = build_verifier([
        {
            "id": "all",
            "enabled": True,
            "prefix": "",
            "condition": {"type": "Indefinite"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key="other/tenant/file", retention_seconds=60, now=NOW
        )
    assert transport.calls == []


@pytest.mark.parametrize("bad_key", [
    "/nexora/backups/tenant-a/file",
    "nexora/backups/tenant-a/../file",
    "nexora/backups//file",
])
def test_unsafe_object_keys_are_rejected(bad_key):
    verifier, _ = build_verifier([
        {
            "id": "all",
            "enabled": True,
            "prefix": "",
            "condition": {"type": "Indefinite"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=bad_key, retention_seconds=60, now=NOW
        )



def test_transport_failure_is_wrapped_as_storage_error():
    transport = FakeTransport(RuntimeError("synthetic transport failure"))
    client = CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT, bucket=BUCKET, api_token=TOKEN, transport=transport
    )

    with pytest.raises(BackupStorageError):
        client.get_bucket_lock_rules()


def test_cloudflare_unsuccessful_response_fails_closed():
    transport = FakeTransport({"success": False, "result": None})
    client = CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT, bucket=BUCKET, api_token=TOKEN, transport=transport
    )

    with pytest.raises(BackupStorageError):
        client.get_bucket_lock_rules()


def test_missing_or_malformed_rules_fail_closed():
    for payload in (
        {"success": True, "result": {}},
        {"success": True, "result": {"rules": "not-a-list"}},
        {"success": True, "result": {"rules": [None]}},
    ):
        transport = FakeTransport(payload)
        client = CloudflareR2ControlPlaneClient(
            account_id=ACCOUNT, bucket=BUCKET, api_token=TOKEN, transport=transport
        )
        with pytest.raises(BackupStorageError):
            client.get_bucket_lock_rules()


def test_matching_rule_with_unknown_condition_fails_closed():
    verifier, _ = build_verifier([
        {
            "id": "unknown-condition",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "FutureUnknown"},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=60, now=NOW
        )


def test_matching_rule_with_malformed_age_fails_closed():
    verifier, _ = build_verifier([
        {
            "id": "bad-age",
            "enabled": True,
            "prefix": "nexora/backups/",
            "condition": {"type": "Age", "maxAgeSeconds": True},
        }
    ])

    with pytest.raises(BackupStorageError):
        verifier.verify_object_retention(
            object_key=KEY, retention_seconds=60, now=NOW
        )


@pytest.mark.parametrize("kwargs", [
    {"account_id": "not-an-account", "bucket": BUCKET, "api_token": TOKEN},
    {"account_id": ACCOUNT, "bucket": "Bad_Bucket", "api_token": TOKEN},
    {"account_id": ACCOUNT, "bucket": "a" + ("b" * 63) + "c", "api_token": TOKEN},
    {"account_id": ACCOUNT, "bucket": BUCKET, "api_token": "bad\nheader"},
    {"account_id": ACCOUNT, "bucket": BUCKET, "api_token": " "},
])
def test_invalid_client_configuration_is_rejected(kwargs):
    with pytest.raises(ValueError):
        CloudflareR2ControlPlaneClient(**kwargs)


def test_invalid_prefix_configuration_is_rejected():
    client = CloudflareR2ControlPlaneClient(
        account_id=ACCOUNT, bucket=BUCKET, api_token=TOKEN,
        transport=FakeTransport({"success": True, "result": {"rules": []}}),
    )
    with pytest.raises(ValueError):
        R2BucketLockPolicyVerifier(client, required_prefix="../")
