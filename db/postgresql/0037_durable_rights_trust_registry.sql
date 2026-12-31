-- NEXORA migration 0037: durable source-rights trust registry and tamper-evident audit.
--
-- Trust records are global governance records (not tenant-owned). All writes
-- are performed by SECURITY DEFINER functions after a signed scope check.
-- Ordinary application roles receive no direct table DML privileges.
-- This is tamper-evident against application-role mutation, not immutable
-- against PostgreSQL superusers, table owners, storage administrators or a
-- compromised database host; independent off-host anchoring is still required.

DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_rights_registry_owner') THEN
        CREATE ROLE nexora_rights_registry_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
END
$roles$;
ALTER ROLE nexora_rights_registry_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;


GRANT USAGE,CREATE ON SCHEMA nexora_private TO nexora_rights_registry_owner;
GRANT EXECUTE ON FUNCTION nexora_private.current_subject_id(),
    nexora_private.current_has_scope(text)
TO nexora_rights_registry_owner;

CREATE TABLE IF NOT EXISTS nexora_private.rights_trust_keys (
    key_id text PRIMARY KEY CHECK (key_id ~ '^[A-Za-z0-9._-]{1,128}$'),
    public_key bytea NOT NULL CHECK (octet_length(public_key)=32),
    reviewer_id text NOT NULL CHECK (length(trim(reviewer_id)) BETWEEN 1 AND 255),
    reviewer_organization text NOT NULL CHECK (length(trim(reviewer_organization)) BETWEEN 1 AND 255),
    authorized_roles text[] NOT NULL CHECK (cardinality(authorized_roles)>0),
    independent_reviewer boolean NOT NULL,
    valid_from_ts bigint NOT NULL CHECK (valid_from_ts>=0),
    valid_until_ts bigint NOT NULL CHECK (valid_until_ts>valid_from_ts),
    registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    registered_by text NOT NULL CHECK (length(trim(registered_by)) BETWEEN 1 AND 255)
);

CREATE TABLE IF NOT EXISTS nexora_private.rights_approvals (
    approval_id text PRIMARY KEY CHECK (length(trim(approval_id)) BETWEEN 1 AND 255),
    provider_id text NOT NULL CHECK (length(trim(provider_id)) BETWEEN 1 AND 200),
    dataset_id text NOT NULL CHECK (length(trim(dataset_id)) BETWEEN 1 AND 200),
    series_key text NOT NULL CHECK (length(trim(series_key)) BETWEEN 1 AND 500),
    territory_code char(2) NOT NULL CHECK (territory_code ~ '^[A-Z]{2}$'),
    revision integer NOT NULL CHECK (revision>0),
    manifest_sha256 char(64) NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    reviewer_id text NOT NULL CHECK (length(trim(reviewer_id)) BETWEEN 1 AND 255),
    reviewer_organization text NOT NULL CHECK (length(trim(reviewer_organization)) BETWEEN 1 AND 255),
    reviewer_role text NOT NULL CHECK (length(trim(reviewer_role)) BETWEEN 1 AND 128),
    review_reference text NOT NULL CHECK (length(trim(review_reference)) BETWEEN 1 AND 500),
    conflict_of_interest_declared boolean NOT NULL CHECK (NOT conflict_of_interest_declared),
    issued_at_ts bigint NOT NULL CHECK (issued_at_ts>=0),
    key_id text NOT NULL REFERENCES nexora_private.rights_trust_keys(key_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    signing_payload bytea NOT NULL CHECK (octet_length(signing_payload) BETWEEN 1 AND 8192),
    signature bytea NOT NULL CHECK (octet_length(signature)=64),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    recorded_by text NOT NULL CHECK (length(trim(recorded_by)) BETWEEN 1 AND 255),
    UNIQUE(provider_id,dataset_id,series_key,territory_code,revision)
);
CREATE INDEX IF NOT EXISTS ix_rights_approvals_exact_scope
    ON nexora_private.rights_approvals(provider_id,dataset_id,series_key,territory_code,revision DESC);

CREATE TABLE IF NOT EXISTS nexora_private.rights_key_revocations (
    key_id text PRIMARY KEY REFERENCES nexora_private.rights_trust_keys(key_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    revoked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revoked_by text NOT NULL CHECK (length(trim(revoked_by)) BETWEEN 1 AND 255),
    reason_code text NOT NULL CHECK (length(trim(reason_code)) BETWEEN 1 AND 128)
);

CREATE TABLE IF NOT EXISTS nexora_private.rights_approval_revocations (
    approval_id text PRIMARY KEY REFERENCES nexora_private.rights_approvals(approval_id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    revoked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revoked_by text NOT NULL CHECK (length(trim(revoked_by)) BETWEEN 1 AND 255),
    reason_code text NOT NULL CHECK (length(trim(reason_code)) BETWEEN 1 AND 128)
);

CREATE TABLE IF NOT EXISTS nexora_private.rights_audit_events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_type text NOT NULL CHECK (event_type IN (
        'trust_key_registered','trust_key_revoked','approval_recorded','approval_revoked'
    )),
    actor_subject text NOT NULL CHECK (length(trim(actor_subject)) BETWEEN 1 AND 255),
    object_id text NOT NULL CHECK (length(trim(object_id)) BETWEEN 1 AND 255),
    event_payload jsonb NOT NULL CHECK (jsonb_typeof(event_payload)='object'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    previous_event_sha256 char(64) NOT NULL CHECK (previous_event_sha256 ~ '^[0-9a-f]{64}$'),
    event_sha256 char(64) NOT NULL UNIQUE CHECK (event_sha256 ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_rights_audit_event_time
    ON nexora_private.rights_audit_events(occurred_at,event_id);

ALTER TABLE nexora_private.rights_trust_keys OWNER TO nexora_rights_registry_owner;
ALTER TABLE nexora_private.rights_approvals OWNER TO nexora_rights_registry_owner;
ALTER TABLE nexora_private.rights_key_revocations OWNER TO nexora_rights_registry_owner;
ALTER TABLE nexora_private.rights_approval_revocations OWNER TO nexora_rights_registry_owner;
ALTER TABLE nexora_private.rights_audit_events OWNER TO nexora_rights_registry_owner;

REVOKE ALL ON nexora_private.rights_trust_keys,
    nexora_private.rights_approvals,
    nexora_private.rights_key_revocations,
    nexora_private.rights_approval_revocations,
    nexora_private.rights_audit_events
FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_rights_registry_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'rights trust and audit records are append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_rights_registry_mutation() FROM PUBLIC;

DO $triggers$
DECLARE
    v_table text;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'rights_trust_keys','rights_approvals','rights_key_revocations',
        'rights_approval_revocations','rights_audit_events'
    ] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS %I_no_update_delete ON nexora_private.%I',
                       v_table,v_table);
        EXECUTE format('CREATE TRIGGER %I_no_update_delete BEFORE UPDATE OR DELETE ON nexora_private.%I FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_rights_registry_mutation()',
                       v_table,v_table);
        EXECUTE format('DROP TRIGGER IF EXISTS %I_no_truncate ON nexora_private.%I',
                       v_table,v_table);
        EXECUTE format('CREATE TRIGGER %I_no_truncate BEFORE TRUNCATE ON nexora_private.%I FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_rights_registry_mutation()',
                       v_table,v_table);
    END LOOP;
END
$triggers$;

CREATE OR REPLACE FUNCTION nexora_private.append_rights_audit_event(
    p_event_type text,p_actor_subject text,p_object_id text,p_event_payload jsonb
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,public
AS $function$
DECLARE
    v_previous char(64);
    v_hash char(64);
    v_id bigint;
    v_material bytea;
BEGIN
    -- Serialize the global chain head so concurrent writers cannot fork it.
    PERFORM pg_advisory_xact_lock(803731904271::bigint);
    SELECT event_sha256 INTO v_previous
      FROM nexora_private.rights_audit_events
     ORDER BY event_id DESC LIMIT 1;
    v_previous := COALESCE(v_previous,repeat('0',64)::char(64));
    v_material := convert_to(
        jsonb_build_object(
            'event_type',p_event_type,'actor_subject',p_actor_subject,
            'object_id',p_object_id,'event_payload',p_event_payload,
            'previous_event_sha256',v_previous::text
        )::text,'UTF8'
    );
    v_hash := encode(public.digest(convert_to(v_previous::text,'UTF8') || v_material,'sha256'),'hex');
    INSERT INTO nexora_private.rights_audit_events(
        event_type,actor_subject,object_id,event_payload,
        previous_event_sha256,event_sha256
    ) VALUES (
        p_event_type,p_actor_subject,p_object_id,p_event_payload,v_previous,v_hash
    ) RETURNING event_id INTO v_id;
    RETURN v_id;
END
$function$;
ALTER FUNCTION nexora_private.append_rights_audit_event(text,text,text,jsonb)
    OWNER TO nexora_rights_registry_owner;
REVOKE ALL ON FUNCTION nexora_private.append_rights_audit_event(text,text,text,jsonb)
    FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.require_rights_registry_admin()
RETURNS text
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE v_actor text;
BEGIN
    v_actor := nexora_private.current_subject_id();
    IF v_actor IS NULL OR length(trim(v_actor))=0
       OR NOT nexora_private.current_has_scope('data_rights:admin') THEN
        RAISE EXCEPTION 'signed data_rights:admin scope is required'
            USING ERRCODE='42501';
    END IF;
    RETURN v_actor;
END
$function$;
ALTER FUNCTION nexora_private.require_rights_registry_admin() OWNER TO nexora_rights_registry_owner;
REVOKE ALL ON FUNCTION nexora_private.require_rights_registry_admin() FROM PUBLIC;

CREATE OR REPLACE FUNCTION nexora_private.register_rights_trust_key(
    p_key_id text,p_public_key bytea,p_reviewer_id text,p_reviewer_organization text,
    p_authorized_roles text[],p_independent_reviewer boolean,
    p_valid_from_ts bigint,p_valid_until_ts bigint
)
RETURNS void
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE v_actor text;
BEGIN
    v_actor := nexora_private.require_rights_registry_admin();
    INSERT INTO nexora_private.rights_trust_keys(
        key_id,public_key,reviewer_id,reviewer_organization,authorized_roles,
        independent_reviewer,valid_from_ts,valid_until_ts,registered_by
    ) VALUES (
        p_key_id,p_public_key,p_reviewer_id,p_reviewer_organization,p_authorized_roles,
        p_independent_reviewer,p_valid_from_ts,p_valid_until_ts,v_actor
    );
    PERFORM nexora_private.append_rights_audit_event(
        'trust_key_registered',v_actor,p_key_id,
        jsonb_build_object('reviewer_id',p_reviewer_id,'organization',p_reviewer_organization,
                           'authorized_roles',to_jsonb(p_authorized_roles),
                           'public_key_sha256',encode(public.digest(p_public_key,'sha256'),'hex'),
                           'valid_from_ts',p_valid_from_ts,'valid_until_ts',p_valid_until_ts)
    );
END
$function$;
ALTER FUNCTION nexora_private.register_rights_trust_key(text,bytea,text,text,text[],boolean,bigint,bigint)
    OWNER TO nexora_rights_registry_owner;

CREATE OR REPLACE FUNCTION nexora_private.record_rights_approval(
    p_approval_id text,p_provider_id text,p_dataset_id text,p_series_key text,
    p_territory_code char(2),p_revision integer,p_manifest_sha256 char(64),
    p_reviewer_id text,p_reviewer_organization text,p_reviewer_role text,
    p_review_reference text,p_conflict_of_interest_declared boolean,p_issued_at_ts bigint,
    p_key_id text,p_signing_payload bytea,p_signature bytea
)
RETURNS void
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_actor text;
    v_key nexora_private.rights_trust_keys%ROWTYPE;
    v_latest integer;
BEGIN
    v_actor := nexora_private.require_rights_registry_admin();
    PERFORM pg_advisory_xact_lock(hashtextextended(
        p_provider_id || ':' || p_dataset_id || ':' || p_series_key || ':' || p_territory_code,0
    ));
    SELECT * INTO v_key FROM nexora_private.rights_trust_keys
     WHERE key_id=p_key_id FOR SHARE;
    IF NOT FOUND OR EXISTS (
        SELECT 1 FROM nexora_private.rights_key_revocations WHERE key_id=p_key_id
    ) OR v_key.independent_reviewer IS NOT TRUE
       OR v_key.reviewer_id<>p_reviewer_id
       OR v_key.reviewer_organization<>p_reviewer_organization
       OR NOT (p_reviewer_role=ANY(v_key.authorized_roles))
       OR NOT ('data_rights:approve'=ANY(v_key.authorized_roles))
       OR p_issued_at_ts<v_key.valid_from_ts OR p_issued_at_ts>=v_key.valid_until_ts
       OR p_conflict_of_interest_declared IS NOT FALSE THEN
        RAISE EXCEPTION 'trust key or reviewer authority is not valid for this approval'
            USING ERRCODE='42501';
    END IF;
    SELECT COALESCE(max(revision),0) INTO v_latest
      FROM nexora_private.rights_approvals
     WHERE provider_id=p_provider_id AND dataset_id=p_dataset_id
       AND series_key=p_series_key AND territory_code=p_territory_code;
    IF p_revision<>v_latest+1 THEN
        RAISE EXCEPTION 'approval revision must increase by exactly one'
            USING ERRCODE='23514';
    END IF;
    INSERT INTO nexora_private.rights_approvals(
        approval_id,provider_id,dataset_id,series_key,territory_code,revision,
        manifest_sha256,reviewer_id,reviewer_organization,reviewer_role,
        review_reference,conflict_of_interest_declared,issued_at_ts,key_id,
        signing_payload,signature,recorded_by
    ) VALUES (
        p_approval_id,p_provider_id,p_dataset_id,p_series_key,p_territory_code,p_revision,
        p_manifest_sha256,p_reviewer_id,p_reviewer_organization,p_reviewer_role,
        p_review_reference,p_conflict_of_interest_declared,p_issued_at_ts,p_key_id,
        p_signing_payload,p_signature,v_actor
    );
    PERFORM nexora_private.append_rights_audit_event(
        'approval_recorded',v_actor,p_approval_id,
        jsonb_build_object('provider_id',p_provider_id,'dataset_id',p_dataset_id,
                           'series_key',p_series_key,'territory_code',p_territory_code,
                           'revision',p_revision,'manifest_sha256',p_manifest_sha256,
                           'key_id',p_key_id,'signature_sha256',
                           encode(public.digest(p_signature,'sha256'),'hex'))
    );
END
$function$;
ALTER FUNCTION nexora_private.record_rights_approval(
    text,text,text,text,char,integer,char,text,text,text,text,boolean,bigint,text,bytea,bytea
) OWNER TO nexora_rights_registry_owner;

CREATE OR REPLACE FUNCTION nexora_private.revoke_rights_trust_key(
    p_key_id text,p_reason_code text
)
RETURNS void
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE v_actor text;
BEGIN
    v_actor := nexora_private.require_rights_registry_admin();
    -- Serialize with active readers and approval creation using the same key row.
    PERFORM 1 FROM nexora_private.rights_trust_keys
     WHERE key_id=p_key_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unknown trust key' USING ERRCODE='23503';
    END IF;
    INSERT INTO nexora_private.rights_key_revocations(key_id,revoked_by,reason_code)
    VALUES(p_key_id,v_actor,p_reason_code);
    PERFORM nexora_private.append_rights_audit_event(
        'trust_key_revoked',v_actor,p_key_id,jsonb_build_object('reason_code',p_reason_code)
    );
END
$function$;
ALTER FUNCTION nexora_private.revoke_rights_trust_key(text,text) OWNER TO nexora_rights_registry_owner;

CREATE OR REPLACE FUNCTION nexora_private.revoke_rights_approval(
    p_approval_id text,p_reason_code text
)
RETURNS void
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE v_actor text;
BEGIN
    v_actor := nexora_private.require_rights_registry_admin();
    -- Serialize with active readers so revocation cannot race a protected write.
    PERFORM 1 FROM nexora_private.rights_approvals
     WHERE approval_id=p_approval_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'unknown rights approval' USING ERRCODE='23503';
    END IF;
    INSERT INTO nexora_private.rights_approval_revocations(approval_id,revoked_by,reason_code)
    VALUES(p_approval_id,v_actor,p_reason_code);
    PERFORM nexora_private.append_rights_audit_event(
        'approval_revoked',v_actor,p_approval_id,jsonb_build_object('reason_code',p_reason_code)
    );
END
$function$;
ALTER FUNCTION nexora_private.revoke_rights_approval(text,text) OWNER TO nexora_rights_registry_owner;

REVOKE ALL ON FUNCTION nexora_private.register_rights_trust_key(text,bytea,text,text,text[],boolean,bigint,bigint),
    nexora_private.record_rights_approval(text,text,text,text,char,integer,char,text,text,text,text,boolean,bigint,text,bytea,bytea),
    nexora_private.revoke_rights_trust_key(text,text),
    nexora_private.revoke_rights_approval(text,text)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.register_rights_trust_key(text,bytea,text,text,text[],boolean,bigint,bigint),
    nexora_private.record_rights_approval(text,text,text,text,char,integer,char,text,text,text,text,boolean,bigint,text,bytea,bytea),
    nexora_private.revoke_rights_trust_key(text,text),
    nexora_private.revoke_rights_approval(text,text)
TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;


DROP FUNCTION IF EXISTS nexora_private.lock_active_rights_approval(text,text,text,char,char,bigint);

CREATE OR REPLACE FUNCTION nexora_private.lock_active_rights_approval(
    p_provider_id text,p_dataset_id text,p_series_key text,p_territory_code char(2),
    p_manifest_sha256 char(64),p_now_ts bigint
)
RETURNS TABLE(
    approval_id text,revision integer,manifest_sha256 char(64),
    key_id text,public_key bytea,signing_payload bytea,signature bytea,
    reviewer_id text,reviewer_organization text,reviewer_role text,
    review_reference text,issued_at_ts bigint,key_valid_from_ts bigint,key_valid_until_ts bigint,
    authorized_roles text[],independent_reviewer boolean
)
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_approval nexora_private.rights_approvals%ROWTYPE;
    v_key nexora_private.rights_trust_keys%ROWTYPE;
BEGIN
    -- A transaction-scoped lock serializes lookup against a newer revision.
    PERFORM pg_advisory_xact_lock(hashtextextended(
        p_provider_id || ':' || p_dataset_id || ':' || p_series_key || ':' || p_territory_code,0
    ));
    SELECT * INTO v_approval
      FROM nexora_private.rights_approvals AS a
     WHERE a.provider_id=p_provider_id AND a.dataset_id=p_dataset_id
       AND a.series_key=p_series_key AND a.territory_code=p_territory_code
     ORDER BY a.revision DESC LIMIT 1
     FOR SHARE;
    IF NOT FOUND OR v_approval.manifest_sha256<>p_manifest_sha256
       OR EXISTS (
           SELECT 1 FROM nexora_private.rights_approval_revocations r
            WHERE r.approval_id=v_approval.approval_id
       ) THEN
        RETURN;
    END IF;
    SELECT k.* INTO v_key FROM nexora_private.rights_trust_keys AS k
     WHERE k.key_id=v_approval.key_id FOR SHARE OF k;
    IF NOT FOUND OR EXISTS (
        SELECT 1 FROM nexora_private.rights_key_revocations r WHERE r.key_id=v_approval.key_id
    ) OR p_now_ts<v_key.valid_from_ts OR p_now_ts>=v_key.valid_until_ts
       OR p_now_ts<v_approval.issued_at_ts THEN
        RETURN;
    END IF;
    RETURN QUERY SELECT v_approval.approval_id,v_approval.revision,
        v_approval.manifest_sha256,v_approval.key_id,v_key.public_key,
        v_approval.signing_payload,v_approval.signature,v_approval.reviewer_id,
        v_approval.reviewer_organization,v_approval.reviewer_role,
        v_approval.review_reference,v_approval.issued_at_ts,
        v_key.valid_from_ts,v_key.valid_until_ts,
        v_key.authorized_roles,v_key.independent_reviewer;
END
$function$;
ALTER FUNCTION nexora_private.lock_active_rights_approval(text,text,text,char,char,bigint)
    OWNER TO nexora_rights_registry_owner;
REVOKE ALL ON FUNCTION nexora_private.lock_active_rights_approval(text,text,text,char,char,bigint)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.lock_active_rights_approval(text,text,text,char,char,bigint)
    TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

-- The market-data runtime needs read-only access to the locked approval
-- verifier so it can hold the approval/key locks during the ingestion write.
GRANT USAGE ON SCHEMA nexora_private TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.lock_active_rights_approval(text,text,text,char,char,bigint)
    TO nexora_market_data_runtime;

CREATE OR REPLACE VIEW nexora_private.active_rights_approvals AS
SELECT approval.*
  FROM nexora_private.rights_approvals AS approval
 WHERE NOT EXISTS (
       SELECT 1 FROM nexora_private.rights_approval_revocations AS revoked
        WHERE revoked.approval_id=approval.approval_id
 )
   AND NOT EXISTS (
       SELECT 1 FROM nexora_private.rights_key_revocations AS revoked
        WHERE revoked.key_id=approval.key_id
 )
   AND NOT EXISTS (
       SELECT 1 FROM nexora_private.rights_approvals AS newer
        WHERE newer.provider_id=approval.provider_id
          AND newer.dataset_id=approval.dataset_id
          AND newer.series_key=approval.series_key
          AND newer.territory_code=approval.territory_code
          AND newer.revision>approval.revision
   );
ALTER VIEW nexora_private.active_rights_approvals OWNER TO nexora_rights_registry_owner;
REVOKE ALL ON nexora_private.active_rights_approvals FROM PUBLIC;
GRANT SELECT ON nexora_private.active_rights_approvals
    TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

COMMENT ON TABLE nexora_private.rights_trust_keys IS
    'Append-only Ed25519 public trust roots. Revocation is represented only by a separate append-only revocation record.';
COMMENT ON TABLE nexora_private.rights_approvals IS
    'Append-only exact-series signed source-rights attestations. Application verifies signing_payload and signature with Ed25519.';
COMMENT ON TABLE nexora_private.rights_audit_events IS
    'Globally serialized SHA-256 hash chain for trust-key and approval lifecycle events. Anchor event_sha256 off-host for stronger tamper evidence.';
