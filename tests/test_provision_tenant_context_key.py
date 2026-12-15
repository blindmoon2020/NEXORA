import hashlib

import pytest

from scripts.provision_tenant_context_key import _require_verified_tls, _tenant_scoped_key


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"sslmode": "prefer"},
        {"sslmode": "require"},
        {"sslmode": "verify-ca"},
    ],
)
def test_context_key_provisioner_rejects_unverified_tls(options):
    with pytest.raises(SystemExit, match="sslmode=verify-full"):
        _require_verified_tls("postgresql://admin@db.example/nexora", lambda _dsn: options)


def test_context_key_provisioner_accepts_verified_tls():
    _require_verified_tls(
        "postgresql://admin@db.example/nexora?sslmode=verify-full",
        lambda _dsn: {"sslmode": "verify-full"},
    )


def test_context_key_provisioner_rejects_invalid_dsn():
    def invalid(_dsn):
        raise ValueError("invalid conninfo")

    with pytest.raises(SystemExit, match="DSN is invalid"):
        _require_verified_tls("not-a-dsn", invalid)



def test_context_key_provisioner_derives_distinct_tenant_signing_material():
    root_secret = bytes.fromhex("ab" * 32)
    tenant_a = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    tenant_b = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

    key_a = _tenant_scoped_key(root_secret, tenant_a)
    key_b = _tenant_scoped_key(root_secret, tenant_b)

    assert key_a == hashlib.sha256(root_secret + tenant_a.encode("ascii")).digest()
    assert key_b == hashlib.sha256(root_secret + tenant_b.encode("ascii")).digest()
    assert key_a != key_b
    assert key_a != root_secret


def test_context_key_provisioner_rejects_short_root_secret():
    with pytest.raises(ValueError, match="at least 32 bytes"):
        _tenant_scoped_key(b"too-short", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


def test_context_key_provisioner_canonicalizes_tenant_uuid():
    root_secret = bytes.fromhex("cd" * 32)
    canonical = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    uppercase = canonical.upper()

    assert _tenant_scoped_key(root_secret, uppercase) == _tenant_scoped_key(root_secret, canonical)
