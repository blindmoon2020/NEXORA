import pytest

from scripts.provision_tenant_context_key import _require_verified_tls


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
