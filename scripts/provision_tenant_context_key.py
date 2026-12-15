"""Provision or revoke a PostgreSQL tenant-context HMAC key.

Run only from a controlled deployment shell using an administrative DSN and
secret-manager injected environment variables. The key is never printed.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from uuid import UUID


_KEY_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _tenant_scoped_key(root_secret: bytes, tenant_id: str) -> bytes:
    """Derive the exact per-tenant HMAC key used by application services."""
    if not isinstance(root_secret, bytes) or len(root_secret) < 32:
        raise ValueError("tenant context root key must contain at least 32 bytes")
    canonical_tenant_id = str(UUID(tenant_id))
    return hashlib.sha256(root_secret + canonical_tenant_id.encode("ascii")).digest()


def _require_verified_tls(dsn: str, conninfo_to_dict) -> None:
    if not isinstance(dsn, str) or not dsn.strip():
        raise SystemExit("administrative PostgreSQL DSN is required")
    try:
        options = conninfo_to_dict(dsn)
    except Exception as exc:
        raise SystemExit("administrative PostgreSQL DSN is invalid") from exc
    if options.get("sslmode") != "verify-full":
        raise SystemExit("administrative PostgreSQL DSN must set sslmode=verify-full")


def main() -> int:
    operation = os.environ.get("NEXORA_TENANT_CONTEXT_KEY_OPERATION", "provision")
    key_id = os.environ.get("NEXORA_TENANT_CONTEXT_KEY_ID", "")
    dsn = os.environ.get("NEXORA_TENANT_CONTEXT_PROVISIONING_DSN", "")
    if not dsn or not _KEY_ID.fullmatch(key_id):
        raise SystemExit("administrative DSN and valid key ID are required")

    try:
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
    except ImportError as exc:
        raise SystemExit("install the reviewed PostgreSQL dependency before provisioning") from exc
    _require_verified_tls(dsn, conninfo_to_dict)

    if operation == "revoke-legacy":
        with psycopg.connect(dsn) as connection:
            with connection.transaction():
                tenant_binding_exists = connection.execute(
                    """SELECT EXISTS (
                           SELECT 1 FROM pg_attribute
                            WHERE attrelid='nexora_private.tenant_context_keys'::regclass
                              AND attname='tenant_id' AND attnum>0 AND NOT attisdropped
                       )"""
                ).fetchone()[0]
                if tenant_binding_exists:
                    raise SystemExit(
                        "revoke-legacy is only valid before migration 0028; use tenant-scoped revoke"
                    )
                changed = connection.execute(
                    """UPDATE nexora_private.tenant_context_keys
                       SET active=false,revoked_at=clock_timestamp()
                       WHERE key_id=%s AND active=true AND revoked_at IS NULL
                       RETURNING key_id""",
                    (key_id,),
                ).fetchone()
                if changed is None:
                    raise SystemExit("active unbound legacy key ID not found")
        return 0

    tenant_id_raw = os.environ.get("NEXORA_TENANT_CONTEXT_TENANT_ID", "")
    try:
        tenant_id = str(UUID(tenant_id_raw))
    except (TypeError, ValueError, AttributeError) as exc:
        raise SystemExit("a valid tenant UUID is required for tenant-scoped key operations") from exc

    if operation == "provision":
        key_hex = os.environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX", "")
        try:
            secret = bytes.fromhex(key_hex)
        except ValueError as exc:
            raise SystemExit("tenant context key must be valid hexadecimal") from exc
        if len(secret) < 32:
            raise SystemExit("tenant context key must contain at least 32 bytes")
        tenant_secret = _tenant_scoped_key(secret, tenant_id)
        with psycopg.connect(dsn) as connection:
            with connection.transaction():
                inserted = connection.execute(
                    """INSERT INTO nexora_private.tenant_context_keys
                       (key_id,tenant_id,secret,active,revoked_at)
                       VALUES (%s,%s,%s,true,NULL)
                       ON CONFLICT (key_id,tenant_id) DO NOTHING
                       RETURNING key_id""",
                    (key_id, tenant_id, tenant_secret),
                ).fetchone()
                if inserted is None:
                    raise SystemExit("key ID already exists; use a new key ID for rotation")
        return 0

    if operation == "revoke":
        with psycopg.connect(dsn) as connection:
            with connection.transaction():
                changed = connection.execute(
                    """UPDATE nexora_private.tenant_context_keys
                       SET active=false,revoked_at=clock_timestamp()
                       WHERE key_id=%s AND tenant_id=%s AND active=true
                       RETURNING key_id""",
                    (key_id, tenant_id),
                ).fetchone()
                if changed is None:
                    raise SystemExit("active key ID not found")
        return 0

    raise SystemExit("NEXORA_TENANT_CONTEXT_KEY_OPERATION must be provision, revoke or revoke-legacy")


if __name__ == "__main__":
    sys.exit(main())
