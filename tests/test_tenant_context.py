import hashlib
import hmac
from uuid import uuid4

import pytest

from nexora.security.tenant_context import sign_tenant_context


KEY = bytes(range(32))
BASE = {
    "tenant_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "subject_id": "user-1",
    "backend_pid": 123,
    "transaction_id": "456",
    "issued_at_ms": 1_800_000_000_000,
    "nonce": "BBBBBBBB-BBBB-4BBB-8BBB-BBBBBBBBBBBB",
    "key_id": "test-v1",
}


def test_tenant_context_signature_is_hmac_sha256_and_normalizes_uuid():
    signature = sign_tenant_context(KEY, **BASE)
    material = "\n".join((
        "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "user-1", "", "123", "456", "1800000000000",
        "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "test-v1",
    )).encode()
    assert signature == hmac.new(KEY, material, hashlib.sha256).hexdigest()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("tenant_id", "tenant id with spaces", "tenant_id must be a normalized identifier"),
        ("subject_id", " user ", "normalized"),
        ("backend_pid", 0, "positive integer"),
        ("transaction_id", "xid", "decimal"),
        ("issued_at_ms", True, "non-negative integer"),
        ("nonce", "bad", "nonce must be a UUID"),
        ("key_id", "bad key", "key_id"),
    ],
)
def test_tenant_context_rejects_malformed_signed_fields(field, value, message):
    args = dict(BASE)
    args[field] = value
    with pytest.raises(ValueError, match=message):
        sign_tenant_context(KEY, **args)


def test_tenant_context_requires_high_entropy_key_and_rejects_newlines():
    with pytest.raises(ValueError, match="at least 32 bytes"):
        sign_tenant_context(b"short", **BASE)
    args = dict(BASE, subject_id="user\nforged")
    with pytest.raises(ValueError, match="line breaks"):
        sign_tenant_context(KEY, **args)


def test_authorization_scope_is_part_of_the_signed_context():
    no_scope = sign_tenant_context(KEY, **BASE)
    with_scope = sign_tenant_context(KEY, **BASE, scopes=("outbox:quarantine:release",))
    sorted_scopes = sign_tenant_context(
        KEY, **BASE, scopes=("portfolio:read", "outbox:quarantine:release")
    )
    reversed_scopes = sign_tenant_context(
        KEY, **BASE, scopes=("outbox:quarantine:release", "portfolio:read")
    )
    assert no_scope != with_scope
    assert sorted_scopes == reversed_scopes
