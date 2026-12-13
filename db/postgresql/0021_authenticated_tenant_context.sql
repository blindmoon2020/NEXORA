-- NEXORA migration 0021: signed, transaction-bound tenant identity.
-- RLS must never trust the caller-mutable nexora.tenant_id custom GUC.
-- The signing key is provisioned out-of-band and is never committed to this repository.

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;

DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_security_owner') THEN
        CREATE ROLE nexora_security_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_runtime') THEN
        CREATE ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_operations_runtime') THEN
        CREATE ROLE nexora_operations_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_api_runtime') THEN
        CREATE ROLE nexora_api_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
END
$roles$;

CREATE SCHEMA IF NOT EXISTS nexora_private AUTHORIZATION nexora_security_owner;
ALTER SCHEMA nexora_private OWNER TO nexora_security_owner;
REVOKE ALL ON SCHEMA nexora_private FROM PUBLIC;

CREATE TABLE IF NOT EXISTS nexora_private.tenant_context_keys (
    key_id text PRIMARY KEY CHECK (key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    secret bytea NOT NULL CHECK (octet_length(secret) >= 32),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revoked_at timestamptz,
    CHECK ((active AND revoked_at IS NULL) OR (NOT active))
);
ALTER TABLE nexora_private.tenant_context_keys OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_context_keys FROM PUBLIC,nexora_runtime,nexora_operations_runtime;

CREATE TABLE IF NOT EXISTS nexora_private.tenant_contexts (
    backend_pid integer NOT NULL,
    transaction_id xid8 NOT NULL,
    tenant_id text NOT NULL CHECK (tenant_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}
    subject_id text NOT NULL CHECK (length(subject_id) BETWEEN 1 AND 255),
    scopes text[] NOT NULL DEFAULT '{}'::text[],
    nonce uuid NOT NULL UNIQUE,
    key_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (backend_pid,transaction_id)
);
ALTER TABLE nexora_private.tenant_contexts OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_contexts FROM PUBLIC,nexora_runtime,nexora_operations_runtime;

CREATE OR REPLACE FUNCTION nexora_private.current_tenant_id()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_tenant_id text;
BEGIN
    SELECT context.tenant_id INTO v_tenant_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN v_tenant_id;
END
$function$;
ALTER FUNCTION nexora_private.current_tenant_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_tenant_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_subject_id()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_subject_id text;
BEGIN
    SELECT context.subject_id INTO v_subject_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN v_subject_id;
END
$function$;
ALTER FUNCTION nexora_private.current_subject_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_subject_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_has_scope(p_scope text)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_allowed boolean;
BEGIN
    SELECT p_scope = ANY(context.scopes) INTO v_allowed
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN COALESCE(v_allowed,false);
END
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
SET search_path = pg_catalog,nexora_private,public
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
    IF p_tenant_id IS NULL OR p_tenant_id !~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}
       OR length(p_subject_id) NOT BETWEEN 1 AND 255
       OR p_subject_id <> btrim(p_subject_id)
       OR p_subject_id ~ E'[\\r\\n]'
       OR p_backend_pid IS NULL OR p_transaction_id IS NULL
       OR p_issued_at_ms IS NULL
       OR p_scopes IS NULL OR cardinality(p_scopes) > 128
       OR EXISTS (
           SELECT 1 FROM unnest(p_scopes) AS scopes(scope)
            WHERE scope IS NULL OR scope !~ '^[a-z][a-z0-9:_-]{0,127}$'
       )
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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
      FROM unnest(p_scopes) AS scopes(scope);
    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        v_scopes || E'\n' || p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := public.hmac(
        convert_to(v_material,'UTF8'),v_secret,'sha256'
    );
    v_supplied_signature := decode(p_signature_hex,'hex');
    FOR v_index IN 0..31 LOOP
        v_diff := v_diff | (
            get_byte(v_expected_signature,v_index) #
            get_byte(v_supplied_signature,v_index)
        );
    END LOOP;
    IF v_diff <> 0 THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private
    TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace trigger-level trust in the mutable GUC as well as RLS policy checks.
CREATE OR REPLACE FUNCTION nexora.enqueue_paper_fill_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $enqueue$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-fill outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.fill.recorded',
        'tenant_id',NEW.tenant_id,
        'fill_id',NEW.fill_id,
        'order_id',NEW.order_id,
        'execution_price',NEW.execution_price,
        'executed_quantity',NEW.executed_quantity,
        'fee_amount',NEW.fee_amount,
        'fee_currency',NEW.fee_currency,
        'executed_at',NEW.executed_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.fill_id::text,'paper.fill.recorded',
        v_payload,v_payload_hash,NEW.executed_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.fill_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-fill outbox event identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$enqueue$;

CREATE OR REPLACE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $lifecycle_outbox$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-order lifecycle outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.order.' || NEW.event_type,
        'tenant_id',NEW.tenant_id,
        'lifecycle_event_id',NEW.lifecycle_event_id,
        'order_id',NEW.order_id,
        'actor_subject',NEW.actor_subject,
        'reason',NEW.reason,
        'occurred_at',NEW.occurred_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.lifecycle_event_id::text,
        'paper.order.' || NEW.event_type,v_payload,v_payload_hash,NEW.occurred_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.lifecycle_event_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-order lifecycle outbox identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$lifecycle_outbox$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
),
    subject_id text NOT NULL CHECK (length(subject_id) BETWEEN 1 AND 255),
    scopes text[] NOT NULL DEFAULT '{}'::text[],
    nonce uuid NOT NULL UNIQUE,
    key_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (backend_pid,transaction_id)
);
ALTER TABLE nexora_private.tenant_contexts OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_contexts FROM PUBLIC,nexora_runtime,nexora_operations_runtime;

CREATE OR REPLACE FUNCTION nexora_private.current_tenant_id()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_tenant_id uuid;
BEGIN
    SELECT context.tenant_id INTO v_tenant_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN v_tenant_id::text;
END
$function$;
ALTER FUNCTION nexora_private.current_tenant_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_tenant_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_subject_id()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_subject_id text;
BEGIN
    SELECT context.subject_id INTO v_subject_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN v_subject_id;
END
$function$;
ALTER FUNCTION nexora_private.current_subject_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_subject_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_has_scope(p_scope text)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_allowed boolean;
BEGIN
    SELECT p_scope = ANY(context.scopes) INTO v_allowed
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN COALESCE(v_allowed,false);
END
$function$;
ALTER FUNCTION nexora_private.current_has_scope(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_has_scope(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.establish_tenant_context(
    p_tenant_id uuid,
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
SET search_path = pg_catalog,nexora_private,public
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
    IF p_tenant_id IS NULL OR p_subject_id IS NULL
       OR length(p_subject_id) NOT BETWEEN 1 AND 255
       OR p_subject_id <> btrim(p_subject_id)
       OR p_subject_id ~ E'[\\r\\n]'
       OR p_backend_pid IS NULL OR p_transaction_id IS NULL
       OR p_issued_at_ms IS NULL
       OR p_scopes IS NULL OR cardinality(p_scopes) > 128
       OR EXISTS (
           SELECT 1 FROM unnest(p_scopes) AS scopes(scope)
            WHERE scope IS NULL OR scope !~ '^[a-z][a-z0-9:_-]{0,127}$'
       )
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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
      FROM unnest(p_scopes) AS scopes(scope);
    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        v_scopes || E'\n' || p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := public.hmac(
        convert_to(v_material,'UTF8'),v_secret,'sha256'
    );
    v_supplied_signature := decode(p_signature_hex,'hex');
    FOR v_index IN 0..31 LOOP
        v_diff := v_diff | (
            get_byte(v_expected_signature,v_index) #
            get_byte(v_supplied_signature,v_index)
        );
    END LOOP;
    IF v_diff <> 0 THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace trigger-level trust in the mutable GUC as well as RLS policy checks.
CREATE OR REPLACE FUNCTION nexora.enqueue_paper_fill_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $enqueue$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-fill outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.fill.recorded',
        'tenant_id',NEW.tenant_id,
        'fill_id',NEW.fill_id,
        'order_id',NEW.order_id,
        'execution_price',NEW.execution_price,
        'executed_quantity',NEW.executed_quantity,
        'fee_amount',NEW.fee_amount,
        'fee_currency',NEW.fee_currency,
        'executed_at',NEW.executed_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.fill_id::text,'paper.fill.recorded',
        v_payload,v_payload_hash,NEW.executed_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.fill_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-fill outbox event identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$enqueue$;

CREATE OR REPLACE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $lifecycle_outbox$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-order lifecycle outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.order.' || NEW.event_type,
        'tenant_id',NEW.tenant_id,
        'lifecycle_event_id',NEW.lifecycle_event_id,
        'order_id',NEW.order_id,
        'actor_subject',NEW.actor_subject,
        'reason',NEW.reason,
        'occurred_at',NEW.occurred_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.lifecycle_event_id::text,
        'paper.order.' || NEW.event_type,v_payload,v_payload_hash,NEW.occurred_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.lifecycle_event_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-order lifecycle outbox identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$lifecycle_outbox$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
 OR p_subject_id IS NULL
       OR length(p_subject_id) NOT BETWEEN 1 AND 255
       OR p_subject_id <> btrim(p_subject_id)
       OR p_subject_id ~ E'[\\r\\n]'
       OR p_backend_pid IS NULL OR p_transaction_id IS NULL
       OR p_issued_at_ms IS NULL
       OR p_scopes IS NULL OR cardinality(p_scopes) > 128
       OR EXISTS (
           SELECT 1 FROM unnest(p_scopes) AS scopes(scope)
            WHERE scope IS NULL OR scope !~ '^[a-z][a-z0-9:_-]{0,127}$'
       )
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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
      FROM unnest(p_scopes) AS scopes(scope);
    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        v_scopes || E'\n' || p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := public.hmac(
        convert_to(v_material,'UTF8'),v_secret,'sha256'
    );
    v_supplied_signature := decode(p_signature_hex,'hex');
    FOR v_index IN 0..31 LOOP
        v_diff := v_diff | (
            get_byte(v_expected_signature,v_index) #
            get_byte(v_supplied_signature,v_index)
        );
    END LOOP;
    IF v_diff <> 0 THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace trigger-level trust in the mutable GUC as well as RLS policy checks.
CREATE OR REPLACE FUNCTION nexora.enqueue_paper_fill_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $enqueue$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-fill outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.fill.recorded',
        'tenant_id',NEW.tenant_id,
        'fill_id',NEW.fill_id,
        'order_id',NEW.order_id,
        'execution_price',NEW.execution_price,
        'executed_quantity',NEW.executed_quantity,
        'fee_amount',NEW.fee_amount,
        'fee_currency',NEW.fee_currency,
        'executed_at',NEW.executed_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.fill_id::text,'paper.fill.recorded',
        v_payload,v_payload_hash,NEW.executed_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.fill_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-fill outbox event identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$enqueue$;

CREATE OR REPLACE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $lifecycle_outbox$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-order lifecycle outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.order.' || NEW.event_type,
        'tenant_id',NEW.tenant_id,
        'lifecycle_event_id',NEW.lifecycle_event_id,
        'order_id',NEW.order_id,
        'actor_subject',NEW.actor_subject,
        'reason',NEW.reason,
        'occurred_at',NEW.occurred_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.lifecycle_event_id::text,
        'paper.order.' || NEW.event_type,v_payload,v_payload_hash,NEW.occurred_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.lifecycle_event_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-order lifecycle outbox identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$lifecycle_outbox$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
),
    subject_id text NOT NULL CHECK (length(subject_id) BETWEEN 1 AND 255),
    scopes text[] NOT NULL DEFAULT '{}'::text[],
    nonce uuid NOT NULL UNIQUE,
    key_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (backend_pid,transaction_id)
);
ALTER TABLE nexora_private.tenant_contexts OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_contexts FROM PUBLIC,nexora_runtime,nexora_operations_runtime;

CREATE OR REPLACE FUNCTION nexora_private.current_tenant_id()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_tenant_id uuid;
BEGIN
    SELECT context.tenant_id INTO v_tenant_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN v_tenant_id::text;
END
$function$;
ALTER FUNCTION nexora_private.current_tenant_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_tenant_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_subject_id()
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_subject_id text;
BEGIN
    SELECT context.subject_id INTO v_subject_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN v_subject_id;
END
$function$;
ALTER FUNCTION nexora_private.current_subject_id() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_subject_id() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.current_has_scope(p_scope text)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora_private
AS $function$
DECLARE
    v_allowed boolean;
BEGIN
    SELECT p_scope = ANY(context.scopes) INTO v_allowed
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    RETURN COALESCE(v_allowed,false);
END
$function$;
ALTER FUNCTION nexora_private.current_has_scope(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.current_has_scope(text) FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.establish_tenant_context(
    p_tenant_id uuid,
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
SET search_path = pg_catalog,nexora_private,public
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
    IF p_tenant_id IS NULL OR p_subject_id IS NULL
       OR length(p_subject_id) NOT BETWEEN 1 AND 255
       OR p_subject_id <> btrim(p_subject_id)
       OR p_subject_id ~ E'[\\r\\n]'
       OR p_backend_pid IS NULL OR p_transaction_id IS NULL
       OR p_issued_at_ms IS NULL
       OR p_scopes IS NULL OR cardinality(p_scopes) > 128
       OR EXISTS (
           SELECT 1 FROM unnest(p_scopes) AS scopes(scope)
            WHERE scope IS NULL OR scope !~ '^[a-z][a-z0-9:_-]{0,127}$'
       )
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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
      FROM unnest(p_scopes) AS scopes(scope);
    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        v_scopes || E'\n' || p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := public.hmac(
        convert_to(v_material,'UTF8'),v_secret,'sha256'
    );
    v_supplied_signature := decode(p_signature_hex,'hex');
    FOR v_index IN 0..31 LOOP
        v_diff := v_diff | (
            get_byte(v_expected_signature,v_index) #
            get_byte(v_supplied_signature,v_index)
        );
    END LOOP;
    IF v_diff <> 0 THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace trigger-level trust in the mutable GUC as well as RLS policy checks.
CREATE OR REPLACE FUNCTION nexora.enqueue_paper_fill_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $enqueue$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-fill outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.fill.recorded',
        'tenant_id',NEW.tenant_id,
        'fill_id',NEW.fill_id,
        'order_id',NEW.order_id,
        'execution_price',NEW.execution_price,
        'executed_quantity',NEW.executed_quantity,
        'fee_amount',NEW.fee_amount,
        'fee_currency',NEW.fee_currency,
        'executed_at',NEW.executed_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.fill_id::text,'paper.fill.recorded',
        v_payload,v_payload_hash,NEW.executed_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.fill_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-fill outbox event identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$enqueue$;

CREATE OR REPLACE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora
AS $lifecycle_outbox$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF nexora_private.current_tenant_id() IS NULL
       OR nexora_private.current_tenant_id() <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for paper-order lifecycle outbox';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.order.' || NEW.event_type,
        'tenant_id',NEW.tenant_id,
        'lifecycle_event_id',NEW.lifecycle_event_id,
        'order_id',NEW.order_id,
        'actor_subject',NEW.actor_subject,
        'reason',NEW.reason,
        'occurred_at',NEW.occurred_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.lifecycle_event_id::text,
        'paper.order.' || NEW.event_type,v_payload,v_payload_hash,NEW.occurred_at,'pending'
    ) ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.lifecycle_event_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-order lifecycle outbox identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$lifecycle_outbox$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (
           SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope)
       )
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,scopes,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_scopes,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
)
       OR cardinality(p_scopes) <> (SELECT count(DISTINCT scope) FROM unnest(p_scopes) AS scopes(scope))
       OR p_nonce IS NULL OR p_key_id IS NULL
       OR p_key_id !~ '^[A-Za-z0-9._-]{1,64}$'
       OR p_signature_hex IS NULL
       OR p_signature_hex !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid tenant context assertion' USING ERRCODE='22023';
    END IF;

    IF p_backend_pid <> pg_backend_pid()
       OR p_transaction_id <> pg_current_xact_id() THEN
        RAISE EXCEPTION 'tenant context assertion is not bound to this transaction'
            USING ERRCODE='28000';
    END IF;

    v_now_ms := floor(extract(epoch FROM clock_timestamp()) * 1000)::bigint;
    IF p_issued_at_ms < v_now_ms - 60000 OR p_issued_at_ms > v_now_ms + 60000 THEN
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

    v_material := p_tenant_id::text || E'\n' || p_subject_id || E'\n' ||
        p_backend_pid::text || E'\n' || p_transaction_id::text || E'\n' ||
        p_issued_at_ms::text || E'\n' || p_nonce::text || E'\n' || p_key_id;
    v_expected_signature := encode(
        public.hmac(convert_to(v_material,'UTF8'),v_secret,'sha256'),'hex'
    );
    IF v_expected_signature <> p_signature_hex THEN
        RAISE EXCEPTION 'tenant context signature is invalid'
            USING ERRCODE='28000';
    END IF;

    INSERT INTO nexora_private.tenant_contexts
        (backend_pid,transaction_id,tenant_id,subject_id,nonce,key_id)
    VALUES
        (p_backend_pid,p_transaction_id,p_tenant_id,p_subject_id,p_nonce,p_key_id);

    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id()
    TO nexora_runtime,nexora_operations_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_runtime,nexora_operations_runtime;

-- Trigger owners also need to resolve the authenticated tenant while enforcing RLS.
DO $grants$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_paper_execution_owner') THEN
        GRANT USAGE ON SCHEMA nexora_private TO nexora_paper_execution_owner;
        GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
            nexora_private.current_subject_id()
            TO nexora_paper_execution_owner;
    END IF;
END
$grants$;

-- Replace every tenant policy's use of the mutable GUC, preserving its other
-- predicates, roles and command. The function returns text so both UUID and
-- text tenant_id columns retain their declared comparison semantics.
DO $policies$
DECLARE
    policy_row record;
    v_using text;
    v_check text;
BEGIN
    FOR policy_row IN
        SELECT policy.polname, relation.relname,
               pg_get_expr(policy.polqual,policy.polrelid) AS using_expr,
               pg_get_expr(policy.polwithcheck,policy.polrelid) AS check_expr
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    LOOP
        v_using := policy_row.using_expr;
        v_check := policy_row.check_expr;
        IF v_using IS NOT NULL THEN
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_using := replace(v_using,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;
        IF v_check IS NOT NULL THEN
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id''::text, true)',
                'nexora_private.current_tenant_id()');
            v_check := replace(v_check,
                'current_setting(''nexora.tenant_id'', true)',
                'nexora_private.current_tenant_id()');
        END IF;

        IF v_using IS NOT NULL AND v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s) WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_using,v_check);
        ELSIF v_using IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I USING (%s)',
                policy_row.polname,policy_row.relname,v_using);
        ELSIF v_check IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON nexora.%I WITH CHECK (%s)',
                policy_row.polname,policy_row.relname,v_check);
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
               COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust a caller-mutable setting';
    END IF;
END
$policies$;
