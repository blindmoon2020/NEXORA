-- NEXORA migration 0030: prohibit reuse of tenant-context HMAC key material.
-- Migration 0028 binds each key row to (key_id, tenant_id). This additional invariant
-- prevents the same secret bytes from being registered under multiple tenant bindings.
-- Existing duplicate key material is a hard migration failure: rotate/re-provision it
-- independently per tenant before retrying; never auto-copy or rewrite production secrets.

DO $preflight$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM nexora_private.tenant_context_keys
         GROUP BY public.digest(secret,'sha256')
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION
          'TENANT-KEY-002: duplicate tenant-context key material exists; rotate each tenant key independently before migration 0030';
    END IF;
END;
$preflight$;

CREATE UNIQUE INDEX IF NOT EXISTS tenant_context_keys_secret_sha256_uq
    ON nexora_private.tenant_context_keys (public.digest(secret,'sha256'));

COMMENT ON INDEX nexora_private.tenant_context_keys_secret_sha256_uq IS
    'Prevents one HMAC secret from authorizing multiple tenant-bound key rows; hash index avoids indexing raw key bytes.';
