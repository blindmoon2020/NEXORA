-- NEXORA migration 0024: make signed tenant context one-shot even in READ ONLY transactions.
--
-- PostgreSQL forbids writing the private context row in a READ ONLY snapshot.
-- A caller can clear transaction-local GUCs, so GUC presence alone is not a
-- durable one-context marker. A transaction-scoped advisory lock is held by
-- PostgreSQL until COMMIT/ROLLBACK and cannot be released with pg_advisory_unlock.

DO $rename$
BEGIN
    IF to_regprocedure(
        'nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'
    ) IS NULL THEN
        ALTER FUNCTION nexora_private.establish_tenant_context(
            text,text,text[],integer,xid8,bigint,uuid,text,text
        ) RENAME TO establish_tenant_context_legacy;
    END IF;
END
$rename$;

REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context_legacy(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.establish_tenant_context(
    p_tenant_id text,
    p_subject_id text,
    p_scopes text[],
    p_backend_pid integer,
    p_transaction_id xid8,
    p_issued_at_ms bigint,
    p_nonce uuid,
    p_key_id text,
    p_signature_hex text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_lock_key integer;
    v_lock_objid oid;
    v_established boolean;
BEGIN
    -- Dedicated advisory-lock namespace: ASCII "NEXO". Derive the marker from
    -- the actual backend and transaction, not caller-supplied assertion fields.
    -- The legacy function below validates the supplied PID/xid and signature.
    v_lock_key := hashtext(
        'nexora-tenant-context:' || pg_backend_pid()::text || ':' || pg_current_xact_id()::text
    );
    v_lock_objid := mod(v_lock_key::bigint + 4294967296,4294967296)::oid;

    IF EXISTS (
        SELECT 1
          FROM pg_locks
         WHERE locktype='advisory'
           AND pid=pg_backend_pid()
           AND classid=1313167183::oid
           AND objid=v_lock_objid
           AND objsubid=2
           AND granted
    ) THEN
        RAISE EXCEPTION 'tenant context is already established for this transaction'
            USING ERRCODE='25001';
    END IF;

    -- Delegate full field validation, freshness, key status, HMAC verification,
    -- and read-write context persistence to the previously reviewed function.
    v_established := nexora_private.establish_tenant_context_legacy(
        p_tenant_id,p_subject_id,p_scopes,p_backend_pid,p_transaction_id,
        p_issued_at_ms,p_nonce,p_key_id,p_signature_hex
    );

    -- Transaction-level lock survives caller changes to custom GUCs and is
    -- automatically released only when the transaction ends.
    PERFORM pg_advisory_xact_lock(1313167183,v_lock_key);
    RETURN v_established;
END
$function$;

ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
