-- NEXORA migration 0038: tenant-scoped durable legacy backup rewrap ledger.
-- This migration depends on 0037 and is intentionally proposed on top of PR #391.
-- Runtime access is through narrow SECURITY DEFINER functions only.

DO $role$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_backup_rewrap_owner') THEN
        CREATE ROLE nexora_backup_rewrap_owner
            NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$role$;

CREATE TABLE nexora.backup_rewrap_operations (
    operation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id) ON DELETE RESTRICT,
    idempotency_key text NOT NULL,
    backup_id text NOT NULL,
    source_locator text NOT NULL,
    source_version text NOT NULL,
    source_sha256 char(64) NOT NULL,
    source_bytes bigint NOT NULL CHECK (source_bytes > 0),
    state text NOT NULL DEFAULT 'RESERVED'
        CHECK (state IN ('RESERVED','COMPLETED','QUARANTINED')),
    lease_token uuid,
    lease_expires_at timestamptz,
    receipt jsonb,
    quarantine_code text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    UNIQUE (tenant_id,idempotency_key),
    UNIQUE (tenant_id,source_locator,source_version,source_sha256),
    CHECK (idempotency_key=btrim(idempotency_key) AND length(idempotency_key) BETWEEN 16 AND 200),
    CHECK (backup_id=btrim(backup_id) AND length(backup_id) BETWEEN 1 AND 128),
    CHECK (source_locator=btrim(source_locator) AND length(source_locator) BETWEEN 1 AND 1024),
    CHECK (source_version=btrim(source_version) AND length(source_version) BETWEEN 1 AND 512),
    CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    CHECK (
        (state='RESERVED' AND lease_token IS NOT NULL AND lease_expires_at IS NOT NULL
            AND receipt IS NULL AND completed_at IS NULL AND quarantine_code IS NULL)
        OR
        (state='COMPLETED' AND lease_token IS NULL AND lease_expires_at IS NULL
            AND receipt IS NOT NULL AND completed_at IS NOT NULL AND quarantine_code IS NULL)
        OR
        (state='QUARANTINED' AND lease_token IS NULL AND lease_expires_at IS NULL
            AND receipt IS NULL AND completed_at IS NULL AND quarantine_code IS NOT NULL)
    )
);

CREATE TABLE nexora.backup_rewrap_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    operation_id uuid NOT NULL,
    event_type text NOT NULL CHECK (event_type IN ('RESERVED','LEASE_TAKEOVER','COMPLETED','QUARANTINED')),
    event_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (tenant_id,operation_id)
        REFERENCES nexora.backup_rewrap_operations(tenant_id,operation_id) ON DELETE RESTRICT
);

ALTER TABLE nexora.backup_rewrap_operations ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.backup_rewrap_operations FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS backup_rewrap_operations_tenant_isolation ON nexora.backup_rewrap_operations;
CREATE POLICY backup_rewrap_operations_tenant_isolation
    ON nexora.backup_rewrap_operations
    USING (tenant_id=NULLIF(nexora_private.current_tenant_id(),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(nexora_private.current_tenant_id(),'')::uuid);

ALTER TABLE nexora.backup_rewrap_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.backup_rewrap_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS backup_rewrap_events_tenant_isolation ON nexora.backup_rewrap_events;
CREATE POLICY backup_rewrap_events_tenant_isolation
    ON nexora.backup_rewrap_events
    USING (tenant_id=NULLIF(nexora_private.current_tenant_id(),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(nexora_private.current_tenant_id(),'')::uuid);

CREATE OR REPLACE FUNCTION nexora.reject_backup_rewrap_event_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    RAISE EXCEPTION 'backup rewrap events are append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora.reject_backup_rewrap_event_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS backup_rewrap_events_immutable ON nexora.backup_rewrap_events;
CREATE TRIGGER backup_rewrap_events_immutable
    BEFORE UPDATE OR DELETE ON nexora.backup_rewrap_events
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_backup_rewrap_event_mutation();

CREATE OR REPLACE FUNCTION nexora.guard_backup_rewrap_operation_update()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    IF ROW(NEW.tenant_id,NEW.idempotency_key,NEW.backup_id,NEW.source_locator,
           NEW.source_version,NEW.source_sha256,NEW.source_bytes,NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.tenant_id,OLD.idempotency_key,OLD.backup_id,OLD.source_locator,
           OLD.source_version,OLD.source_sha256,OLD.source_bytes,OLD.created_at) THEN
        RAISE EXCEPTION 'backup rewrap identity is immutable'
            USING ERRCODE='42501';
    END IF;
    IF OLD.state IN ('COMPLETED','QUARANTINED') THEN
        RAISE EXCEPTION 'terminal backup rewrap operation is immutable'
            USING ERRCODE='42501';
    END IF;
    IF NEW.state NOT IN ('RESERVED','COMPLETED','QUARANTINED') THEN
        RAISE EXCEPTION 'invalid backup rewrap state transition'
            USING ERRCODE='22023';
    END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION nexora.guard_backup_rewrap_operation_update() FROM PUBLIC;
DROP TRIGGER IF EXISTS backup_rewrap_operation_guard ON nexora.backup_rewrap_operations;
CREATE TRIGGER backup_rewrap_operation_guard
    BEFORE UPDATE ON nexora.backup_rewrap_operations
    FOR EACH ROW EXECUTE FUNCTION nexora.guard_backup_rewrap_operation_update();

GRANT USAGE ON SCHEMA nexora,nexora_private,public TO nexora_backup_rewrap_owner;
GRANT CREATE ON SCHEMA nexora TO nexora_backup_rewrap_owner;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id() TO nexora_backup_rewrap_owner;
GRANT EXECUTE ON FUNCTION nexora_private.current_has_scope(text) TO nexora_backup_rewrap_owner;
GRANT SELECT,INSERT,UPDATE ON nexora.backup_rewrap_operations TO nexora_backup_rewrap_owner;
GRANT SELECT,INSERT ON nexora.backup_rewrap_events TO nexora_backup_rewrap_owner;
GRANT USAGE,SELECT ON SEQUENCE nexora.backup_rewrap_events_event_id_seq TO nexora_backup_rewrap_owner;

CREATE OR REPLACE FUNCTION nexora.begin_backup_rewrap(
    p_idempotency_key text,
    p_backup_id text,
    p_source_locator text,
    p_source_version text,
    p_source_sha256 text,
    p_source_bytes bigint,
    p_lease_token uuid,
    p_lease_seconds integer DEFAULT 300
)
RETURNS TABLE(operation_id uuid,state text,lease_token uuid,lease_expires_at timestamptz,receipt jsonb)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_now timestamptz := clock_timestamp();
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_idempotency_key IS NULL OR p_idempotency_key<>btrim(p_idempotency_key)
       OR length(p_idempotency_key) NOT BETWEEN 16 AND 200
       OR p_backup_id IS NULL OR p_backup_id<>btrim(p_backup_id)
       OR length(p_backup_id) NOT BETWEEN 1 AND 128
       OR p_source_locator IS NULL OR p_source_locator<>btrim(p_source_locator)
       OR length(p_source_locator) NOT BETWEEN 1 AND 1024
       OR p_source_version IS NULL OR p_source_version<>btrim(p_source_version)
       OR length(p_source_version) NOT BETWEEN 1 AND 512
       OR p_source_sha256 IS NULL OR p_source_sha256 !~ '^[0-9a-f]{64}
       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR p_receipt IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids') IS DISTINCT FROM 'array'
       OR CASE WHEN jsonb_typeof(p_receipt->'approval_ids')='array'
               THEN jsonb_array_length(p_receipt->'approval_ids') ELSE -1 END <> 2
       OR jsonb_typeof(p_receipt->'approval_ids'->0) IS DISTINCT FROM 'string'
       OR jsonb_typeof(p_receipt->'approval_ids'->1) IS DISTINCT FROM 'string'
       OR COALESCE(length(btrim(p_receipt->'approval_ids'->>0)),0)=0
       OR COALESCE(length(btrim(p_receipt->'approval_ids'->>1)),0)=0
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR COALESCE(p_receipt->>'destination_sha256','') !~ '^[0-9a-f]{64}
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id' IS DISTINCT FROM v_row.backup_id
       OR p_receipt->>'source_sha256' IS DISTINCT FROM btrim(v_row.source_sha256)
       OR CASE WHEN COALESCE(p_receipt->>'source_bytes','') ~ '^[0-9]+
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;
REVOKE CREATE ON SCHEMA nexora FROM nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR CASE WHEN COALESCE(p_receipt->>'destination_bytes','') ~ '^[0-9]+
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

               THEN (p_receipt->>'destination_bytes')::bigint ELSE 0 END <= 0
       OR CASE WHEN COALESCE(p_receipt->>'source_bytes','') ~ '^[0-9]+
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

               THEN (p_receipt->>'source_bytes')::bigint ELSE 0 END <= 0
       OR jsonb_typeof(p_receipt->'destination_immutable') IS DISTINCT FROM 'boolean'
       OR CASE WHEN jsonb_typeof(p_receipt->'destination_immutable')='boolean'
               THEN (p_receipt->>'destination_immutable')::boolean ELSE false END IS DISTINCT FROM true
       OR jsonb_typeof(p_receipt->'destination_legal_hold') IS DISTINCT FROM 'boolean'
       OR COALESCE(length(btrim(p_receipt->>'manifest_id')),0)=0
       OR COALESCE(length(btrim(p_receipt->>'destination_object_ref')),0)=0
       OR COALESCE(length(btrim(p_receipt->>'destination_version_id')),0)=0
       OR COALESCE(length(btrim(p_receipt->>'destination_etag')),0)=0
       OR p_receipt->>'tenant_id' IS DISTINCT FROM v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

               THEN (p_receipt->>'source_bytes')::bigint ELSE -1 END <> v_row.source_bytes
       OR p_receipt->>'source_version' IS DISTINCT FROM v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR CASE WHEN COALESCE(p_receipt->>'destination_bytes','') ~ '^[0-9]+
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

               THEN (p_receipt->>'destination_bytes')::bigint ELSE 0 END <= 0
       OR CASE WHEN COALESCE(p_receipt->>'source_bytes','') ~ '^[0-9]+
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

               THEN (p_receipt->>'source_bytes')::bigint ELSE 0 END <= 0
       OR jsonb_typeof(p_receipt->'destination_immutable') IS DISTINCT FROM 'boolean'
       OR CASE WHEN jsonb_typeof(p_receipt->'destination_immutable')='boolean'
               THEN (p_receipt->>'destination_immutable')::boolean ELSE false END IS DISTINCT FROM true
       OR jsonb_typeof(p_receipt->'destination_legal_hold') IS DISTINCT FROM 'boolean'
       OR COALESCE(length(btrim(p_receipt->>'manifest_id')),0)=0
       OR COALESCE(length(btrim(p_receipt->>'destination_object_ref')),0)=0
       OR COALESCE(length(btrim(p_receipt->>'destination_version_id')),0)=0
       OR COALESCE(length(btrim(p_receipt->>'destination_etag')),0)=0
       OR p_receipt->>'tenant_id' IS DISTINCT FROM v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(public.digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';

       OR p_source_bytes IS NULL OR p_source_bytes<=0
       OR p_lease_token IS NULL
       OR p_lease_seconds IS NULL OR p_lease_seconds NOT BETWEEN 30 AND 900 THEN
        RAISE EXCEPTION 'invalid backup rewrap reservation input' USING ERRCODE='22023';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-idempotency:'||v_tenant::text||':'||p_idempotency_key,0));
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'backup-rewrap-source:'||v_tenant::text||':'||p_source_locator||':'||p_source_version||':'||p_source_sha256,0));

    SELECT * INTO v_row
      FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant
       AND (o.idempotency_key=p_idempotency_key
            OR (o.source_locator=p_source_locator AND o.source_version=p_source_version
                AND o.source_sha256=p_source_sha256))
     FOR UPDATE;

    IF FOUND THEN
        IF ROW(v_row.idempotency_key,v_row.backup_id,v_row.source_locator,
               v_row.source_version,v_row.source_sha256,v_row.source_bytes)
           IS DISTINCT FROM
           ROW(p_idempotency_key,p_backup_id,p_source_locator,
               p_source_version,p_source_sha256,p_source_bytes) THEN
            RAISE EXCEPTION 'backup rewrap idempotency or source replay conflict'
                USING ERRCODE='23505';
        END IF;
        IF v_row.state IN ('COMPLETED','QUARANTINED') THEN
            RETURN QUERY SELECT v_row.operation_id,v_row.state,NULL::uuid,
                                NULL::timestamptz,v_row.receipt;
            RETURN;
        END IF;
        IF v_row.lease_expires_at > v_now THEN
            RETURN QUERY SELECT v_row.operation_id,'IN_PROGRESS'::text,NULL::uuid,
                                v_row.lease_expires_at,NULL::jsonb;
            RETURN;
        END IF;
        UPDATE nexora.backup_rewrap_operations AS o
           SET lease_token=p_lease_token,
               lease_expires_at=v_now+make_interval(secs=>p_lease_seconds)
         WHERE o.tenant_id=v_tenant AND o.operation_id=v_row.operation_id
         RETURNING * INTO v_row;
        INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
        VALUES (v_tenant,v_row.operation_id,'LEASE_TAKEOVER',
                jsonb_build_object('lease_expires_at',v_row.lease_expires_at));
        RETURN QUERY SELECT v_row.operation_id,'RESERVED'::text,v_row.lease_token,
                            v_row.lease_expires_at,NULL::jsonb;
        RETURN;
    END IF;

    INSERT INTO nexora.backup_rewrap_operations(
        tenant_id,idempotency_key,backup_id,source_locator,source_version,
        source_sha256,source_bytes,state,lease_token,lease_expires_at
    ) VALUES (
        v_tenant,p_idempotency_key,p_backup_id,p_source_locator,p_source_version,
        p_source_sha256,p_source_bytes,'RESERVED',p_lease_token,
        v_now+make_interval(secs=>p_lease_seconds)
    ) RETURNING * INTO v_row;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,v_row.operation_id,'RESERVED','{}'::jsonb);
    RETURN QUERY SELECT v_row.operation_id,v_row.state,v_row.lease_token,
                        v_row.lease_expires_at,NULL::jsonb;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.complete_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_receipt jsonb
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
    v_row nexora.backup_rewrap_operations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_operation_id IS NULL OR p_lease_token IS NULL OR jsonb_typeof(p_receipt)<>'object'
       OR NOT (p_receipt ?& ARRAY[
           'tenant_id','backup_id','source_sha256','source_bytes','source_version',
           'destination_object_ref','destination_version_id','destination_sha256',
           'destination_bytes','destination_etag','destination_retention_until',
           'destination_immutable','destination_legal_hold','manifest_id','approval_ids'
       ])
       OR p_receipt ?| ARRAY['plaintext','plaintext_key','wrapped_key','wrapped_data_key','nonce','dek'] THEN
        RAISE EXCEPTION 'backup rewrap receipt is incomplete or contains forbidden material'
            USING ERRCODE='22023';
    END IF;
    IF jsonb_typeof(p_receipt->'approval_ids')<>'array'
       OR jsonb_array_length(p_receipt->'approval_ids')<>2
       OR p_receipt->'approval_ids'->>0=p_receipt->'approval_ids'->>1
       OR p_receipt->>'destination_sha256' !~ '^[0-9a-f]{64}$'
       OR (p_receipt->>'destination_bytes')::bigint<=0
       OR (p_receipt->>'source_bytes')::bigint<=0
       OR (p_receipt->>'destination_immutable')::boolean IS DISTINCT FROM true
       OR (p_receipt->>'tenant_id')<>v_tenant::text THEN
        RAISE EXCEPTION 'backup rewrap receipt fields failed validation'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_row FROM nexora.backup_rewrap_operations AS o
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
     FOR UPDATE;
    IF NOT FOUND OR v_row.state<>'RESERVED' OR v_row.lease_token<>p_lease_token
       OR v_row.lease_expires_at<=clock_timestamp() THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    IF p_receipt->>'backup_id'<>v_row.backup_id
       OR p_receipt->>'source_sha256'<>btrim(v_row.source_sha256)
       OR (p_receipt->>'source_bytes')::bigint<>v_row.source_bytes
       OR p_receipt->>'source_version'<>v_row.source_version THEN
        RAISE EXCEPTION 'backup rewrap receipt does not match reserved source'
            USING ERRCODE='23514';
    END IF;

    UPDATE nexora.backup_rewrap_operations AS o
       SET state='COMPLETED',receipt=p_receipt,lease_token=NULL,
           lease_expires_at=NULL,completed_at=clock_timestamp()
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'COMPLETED',
            jsonb_build_object('receipt_sha256',encode(digest(p_receipt::text,'sha256'),'hex')));
    RETURN true;
END
$function$;

CREATE OR REPLACE FUNCTION nexora.quarantine_backup_rewrap(
    p_operation_id uuid,
    p_lease_token uuid,
    p_reason_code text
)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid := NULLIF(nexora_private.current_tenant_id(),'')::uuid;
BEGIN
    IF v_tenant IS NULL OR NOT nexora_private.current_has_scope('backup:rewrap') THEN
        RAISE EXCEPTION 'backup:rewrap scope is required' USING ERRCODE='42501';
    END IF;
    IF p_reason_code IS NULL OR p_reason_code !~ '^[a-z][a-z0-9_]{2,63}$' THEN
        RAISE EXCEPTION 'invalid backup rewrap quarantine code' USING ERRCODE='22023';
    END IF;
    UPDATE nexora.backup_rewrap_operations AS o
       SET state='QUARANTINED',quarantine_code=p_reason_code,
           lease_token=NULL,lease_expires_at=NULL
     WHERE o.tenant_id=v_tenant AND o.operation_id=p_operation_id
       AND o.state='RESERVED' AND o.lease_token=p_lease_token
       AND o.lease_expires_at>clock_timestamp();
    IF NOT FOUND THEN
        RAISE EXCEPTION 'backup rewrap lease is stale or no longer owned'
            USING ERRCODE='40001';
    END IF;
    INSERT INTO nexora.backup_rewrap_events(tenant_id,operation_id,event_type,event_payload)
    VALUES (v_tenant,p_operation_id,'QUARANTINED',
            jsonb_build_object('reason_code',p_reason_code));
    RETURN true;
END
$function$;

ALTER FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb)
    OWNER TO nexora_backup_rewrap_owner;
ALTER FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text)
    OWNER TO nexora_backup_rewrap_owner;

REVOKE ALL ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) FROM PUBLIC;
REVOKE ALL ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.begin_backup_rewrap(text,text,text,text,text,bigint,uuid,integer) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.complete_backup_rewrap(uuid,uuid,jsonb) TO nexora_runtime;
GRANT EXECUTE ON FUNCTION nexora.quarantine_backup_rewrap(uuid,uuid,text) TO nexora_runtime;

COMMENT ON TABLE nexora.backup_rewrap_operations IS
    'Tenant-scoped idempotency and lease ledger for separately authorized legacy backup rewrap; completed receipts are immutable.';
COMMENT ON TABLE nexora.backup_rewrap_events IS
    'Append-only tenant-scoped audit events for legacy backup rewrap reservation, lease takeover, completion and quarantine.';
