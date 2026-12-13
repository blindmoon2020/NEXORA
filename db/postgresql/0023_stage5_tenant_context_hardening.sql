-- NEXORA migration 0023: signed read-only context, tenant registry RLS and routine audit.
-- Migration 0021 persists transaction contexts for normal transactions. A read-only
-- repeatable-read restore snapshot cannot INSERT that context, so this migration adds
-- a signed transaction-bound GUC fallback which is re-verified on every RLS lookup.

-- IF NOT EXISTS does not relocate an already-installed extension. Normalize pgcrypto
-- into public so the schema-qualified HMAC/digest calls below are deterministic.
DO $crypto$
DECLARE
    extension_schema name;
BEGIN
    SELECT ns.nspname INTO extension_schema
      FROM pg_extension AS ext
      JOIN pg_namespace AS ns ON ns.oid=ext.extnamespace
     WHERE ext.extname='pgcrypto';
    IF extension_schema IS NULL THEN
        EXECUTE 'CREATE EXTENSION pgcrypto WITH SCHEMA public';
    ELSIF extension_schema<>'public' THEN
        EXECUTE 'ALTER EXTENSION pgcrypto SET SCHEMA public';
    END IF;
END
$crypto$;

-- Runtime identities must not create objects in the extension schema.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.verified_tenant_context()
RETURNS TABLE(tenant_id text,subject_id text,scopes text[])
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_material_hex text;
    v_signature_hex text;
    v_material text;
    v_fields text[];
    v_scopes text[];
    v_backend_pid integer;
    v_transaction_id xid8;
    v_issued_at_ms bigint;
    v_secret bytea;
    v_expected_signature bytea;
    v_supplied_signature bytea;
    v_diff integer := 0;
    v_index integer;
BEGIN
    SELECT context.tenant_id,context.subject_id,context.scopes
      INTO tenant_id,subject_id,scopes
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF FOUND THEN
        RETURN NEXT;
        RETURN;
    END IF;

    v_material_hex := current_setting('nexora.tenant_assertion',true);
    v_signature_hex := current_setting('nexora.tenant_signature',true);
    IF v_material_hex IS NULL OR v_material_hex=''
       OR v_signature_hex IS NULL OR v_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RETURN;
    END IF;

    BEGIN
        v_material := convert_from(decode(v_material_hex,'hex'),'UTF8');
        v_fields := string_to_array(v_material,E'\n');
        IF cardinality(v_fields)<>8
           OR v_fields[1] !~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'
           OR v_fields[2] IS NULL OR length(v_fields[2]) NOT BETWEEN 1 AND 255
           OR v_fields[2]<>btrim(v_fields[2]) OR v_fields[2] ~ E'[\r\n]'
           OR v_fields[4] !~ '^[1-9][0-9]{0,9}$'
           OR v_fields[5] !~ '^[0-9]+$'
           OR v_fields[6] !~ '^[0-9]+$'
           OR v_fields[7] !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
           OR v_fields[8] !~ '^[A-Za-z0-9._-]{1,64}$' THEN
            RETURN;
        END IF;
        v_backend_pid := v_fields[4]::integer;
        v_transaction_id := v_fields[5]::xid8;
        v_issued_at_ms := v_fields[6]::bigint;
        IF v_fields[3]='' THEN
            v_scopes := ARRAY[]::text[];
        ELSE
            v_scopes := string_to_array(v_fields[3],',');
        END IF;
        IF cardinality(v_scopes)>128
           OR EXISTS (
               SELECT 1 FROM unnest(v_scopes) AS item(scope)
                WHERE item.scope IS NULL OR item.scope !~ '^[a-z][a-z0-9:_-]{0,127}$'
           )
           OR cardinality(v_scopes) <> (
               SELECT count(DISTINCT item.scope) FROM unnest(v_scopes) AS item(scope)
           )
           OR COALESCE((
               SELECT string_agg(item.scope,',' ORDER BY item.scope)
                 FROM unnest(v_scopes) AS item(scope)
           ),'') <> v_fields[3] THEN
            RETURN;
        END IF;
    EXCEPTION WHEN OTHERS THEN
        RETURN;
    END;

    IF v_backend_pid<>pg_backend_pid()
       OR v_transaction_id<>pg_current_xact_id() THEN
        RETURN;
    END IF;
    -- Freshness is enforced by establish_tenant_context at transaction start.
    -- The signed assertion is bound to this backend PID and xid8, so it remains
    -- valid for long-running read-only backup snapshots without enabling replay.

    SELECT secret INTO v_secret
      FROM nexora_private.tenant_context_keys
     WHERE key_id=v_fields[8] AND active=true AND revoked_at IS NULL;
    IF v_secret IS NULL THEN
        RETURN;
    END IF;

    v_expected_signature := public.hmac(
        convert_to(v_material,'UTF8'),v_secret,'sha256'::text
    );
    v_supplied_signature := decode(v_signature_hex,'hex');
    FOR v_index IN 0..31 LOOP
        v_diff := v_diff | (
            get_byte(v_expected_signature,v_index) #
            get_byte(v_supplied_signature,v_index)
        );
    END LOOP;
    IF v_diff<>0 THEN
        RETURN;
    END IF;

    tenant_id := v_fields[1];
    subject_id := v_fields[2];
    scopes := v_scopes;
    RETURN NEXT;
END
$function$;
ALTER FUNCTION nexora_private.verified_tenant_context() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.verified_tenant_context() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_tenant_id()
RETURNS text
LANGUAGE sql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
    SELECT context.tenant_id
      FROM nexora_private.verified_tenant_context() AS context
$function$;
ALTER FUNCTION nexora_private.current_tenant_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_tenant_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_subject_id()
RETURNS text
LANGUAGE sql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
    SELECT context.subject_id
      FROM nexora_private.verified_tenant_context() AS context
$function$;
ALTER FUNCTION nexora_private.current_subject_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_subject_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_has_scope(p_scope text)
RETURNS boolean
LANGUAGE sql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
    SELECT COALESCE((
        SELECT p_scope=ANY(context.scopes)
          FROM nexora_private.verified_tenant_context() AS context
    ),false)
$function$;
ALTER FUNCTION nexora_private.current_has_scope(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_has_scope(text) FROM PUBLIC;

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
    v_secret bytea;
    v_material text;
    v_scopes text;
    v_expected_signature bytea;
    v_supplied_signature bytea;
    v_diff integer := 0;
    v_index integer;
    v_now_ms bigint;
BEGIN
    IF p_tenant_id IS NULL
       OR p_tenant_id !~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'
       OR p_subject_id IS NULL
       OR length(p_subject_id) NOT BETWEEN 1 AND 255
       OR p_subject_id <> btrim(p_subject_id)
       OR p_subject_id ~ E'[\r\n]'
       OR p_backend_pid IS NULL
       OR p_transaction_id IS NULL
       OR p_issued_at_ms IS NULL
       OR p_scopes IS NULL
       OR cardinality(p_scopes)>128
       OR EXISTS (
           SELECT 1 FROM unnest(p_scopes) AS item(scope)
            WHERE item.scope IS NULL OR item.scope !~ '^[a-z][a-z0-9:_-]{0,127}$'
       )
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT item.scope) FROM unnest(p_scopes) AS item(scope)
       )
       OR p_nonce IS NULL
       OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid<>pg_backend_pid()
       OR p_transaction_id<>pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp())*1000)::bigint;
    IF p_issued_at_ms<v_now_ms-60000 OR p_issued_at_ms>v_now_ms+60000 THEN
        RAISE EXCEPTION 'tenant context assertion has expired or is not yet valid'
            USING ERRCODE='28000';
    END IF;

    SELECT secret INTO v_secret
      FROM nexora_private.tenant_context_keys
     WHERE key_id=p_key_id AND active=true AND revoked_at IS NULL;
    IF v_secret IS NULL THEN
        RAISE EXCEPTION 'tenant context signing key is unavailable'
            USING ERRCODE='28000';
    END IF;

    SELECT COALESCE(string_agg(scope,',' ORDER BY scope),'') INTO v_scopes
      FROM unnest(p_scopes) AS item(scope);
    v_material := p_tenant_id || E'\n' || p_subject_id || E'\n' ||
        v_scopes || E'\n' || p_backend_pid::text || E'\n' ||
        p_transaction_id::text || E'\n' || p_issued_at_ms::text ||
        E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := public.hmac(
        convert_to(v_material,'UTF8'),v_secret,'sha256'::text
    );
    v_supplied_signature := decode(p_signature_hex,'hex');
    FOR v_index IN 0..31 LOOP
        v_diff := v_diff | (
            get_byte(v_expected_signature,v_index) #
            get_byte(v_supplied_signature,v_index)
        );
    END LOOP;
    IF v_diff<>0 THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    -- A transaction gets one context. Read-write transactions also have a
    -- unique backend/xid row; read-only transactions use the signed assertion GUC.
    IF COALESCE(current_setting('nexora.tenant_assertion',true),'')<>''
       OR EXISTS (
           SELECT 1 FROM nexora_private.tenant_contexts AS existing
            WHERE existing.backend_pid=pg_backend_pid()
              AND existing.transaction_id=pg_current_xact_id()
       ) THEN
        RAISE EXCEPTION 'tenant context is already established for this transaction'
            USING ERRCODE='25001';
    END IF;

    -- GUCs are mutable, but the complete assertion and signature are verified by
    -- verified_tenant_context() for every RLS decision. Hex avoids line wrapping.
    PERFORM set_config(
        'nexora.tenant_assertion',
        encode(convert_to(v_material,'UTF8'),'hex'),
        true
    );
    PERFORM set_config('nexora.tenant_signature',p_signature_hex,true);

    -- Read-only repeatable-read snapshot transactions cannot write context rows.
    IF current_setting('transaction_read_only')='on' THEN
        RETURN true;
    END IF;

    -- Reclaim completed contexts in bounded batches to prevent request-volume growth.
    DELETE FROM nexora_private.tenant_contexts AS stale
     WHERE stale.ctid IN (
         SELECT candidate.ctid
           FROM nexora_private.tenant_contexts AS candidate
          WHERE pg_xact_status(candidate.transaction_id) IS DISTINCT FROM 'in progress'
          ORDER BY candidate.created_at
          LIMIT 256
     );

    INSERT INTO nexora_private.tenant_contexts(
        backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id
    ) VALUES (
        p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

-- The tenant registry itself must not reveal other customers to a runtime role.
ALTER TABLE nexora.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.tenants FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenants_authenticated_isolation ON nexora.tenants;
CREATE POLICY tenants_authenticated_isolation ON nexora.tenants
USING (tenant_id::text=nexora_private.current_tenant_id())
WITH CHECK (tenant_id::text=nexora_private.current_tenant_id());

-- Existing routines outside the tenant-context layer must never read the mutable GUC.
DO $routines$
DECLARE
    routine_row record;
    v_definition text;
BEGIN
    FOR routine_row IN
        SELECT procedure.oid
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
         WHERE namespace.nspname='nexora'
           AND procedure.prosrc LIKE '%current_setting(%nexora.tenant_id%'
    LOOP
        v_definition := pg_get_functiondef(routine_row.oid);
        v_definition := regexp_replace(
            v_definition,
            'current_setting\(''nexora\.tenant_id''(::text)?\s*,\s*true\)',
            'nexora_private.current_tenant_id()',
            'g'
        );
        EXECUTE v_definition;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
         WHERE namespace.nspname='nexora'
           AND procedure.prosrc LIKE '%current_setting(%nexora.tenant_id%'
    ) THEN
        RAISE EXCEPTION 'NEXORA routine still trusts the mutable tenant GUC';
    END IF;
END
$routines$;

