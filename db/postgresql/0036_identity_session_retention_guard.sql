-- NEXORA migration 0036: fail-closed, tenant-scoped verified-session retention.
--
-- No retention duration is invented. A tenant has no cleanup permission until
-- an accountable reviewer provisions an enabled, versioned policy with a
-- recorded approval evidence digest. Session revocation and membership audit
-- ledgers remain append-only and are never purged by this function.

CREATE TABLE IF NOT EXISTS nexora_private.identity_session_retention_policies (
    tenant_id uuid NOT NULL,
    policy_version integer NOT NULL CHECK (policy_version > 0),
    retention_after_expiry_seconds integer NOT NULL
        CHECK (retention_after_expiry_seconds >= 0),
    enabled boolean NOT NULL,
    approved_by text,
    approval_evidence_sha256 char(64),
    approved_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, policy_version),
    CHECK (
        (enabled
         AND approved_by IS NOT NULL
         AND length(trim(approved_by)) BETWEEN 1 AND 255
         AND approval_evidence_sha256 IS NOT NULL
         AND approval_evidence_sha256 ~ '^[0-9a-f]{64}$'
         AND approved_at IS NOT NULL)
        OR
        (NOT enabled
         AND approved_by IS NULL
         AND approval_evidence_sha256 IS NULL
         AND approved_at IS NULL)
    )
);
ALTER TABLE nexora_private.identity_session_retention_policies OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.identity_session_retention_policies
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.guard_identity_session_retention_policy_version()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_latest integer;
BEGIN
    PERFORM pg_advisory_xact_lock(
        hashtextextended(NEW.tenant_id::text || ':identity-session-retention-policy', 0)
    );
    SELECT COALESCE(max(policy_version), 0)
      INTO v_latest
      FROM nexora_private.identity_session_retention_policies
     WHERE tenant_id=NEW.tenant_id;
    IF NEW.policy_version <> v_latest + 1 THEN
        RAISE EXCEPTION 'identity session retention policy version must increase by exactly one'
            USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.guard_identity_session_retention_policy_version()
    FROM PUBLIC;
DROP TRIGGER IF EXISTS identity_session_retention_policy_version_guard
    ON nexora_private.identity_session_retention_policies;
CREATE TRIGGER identity_session_retention_policy_version_guard
BEFORE INSERT ON nexora_private.identity_session_retention_policies
FOR EACH ROW EXECUTE FUNCTION nexora_private.guard_identity_session_retention_policy_version();

CREATE OR REPLACE FUNCTION nexora_private.reject_identity_session_retention_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'identity session retention evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_identity_session_retention_mutation()
    FROM PUBLIC;

DROP TRIGGER IF EXISTS identity_session_retention_policy_no_update_delete
    ON nexora_private.identity_session_retention_policies;
CREATE TRIGGER identity_session_retention_policy_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.identity_session_retention_policies
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_identity_session_retention_mutation();
DROP TRIGGER IF EXISTS identity_session_retention_policy_no_truncate
    ON nexora_private.identity_session_retention_policies;
CREATE TRIGGER identity_session_retention_policy_no_truncate
BEFORE TRUNCATE ON nexora_private.identity_session_retention_policies
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_identity_session_retention_mutation();

CREATE TABLE IF NOT EXISTS nexora_private.identity_session_cleanup_audit (
    cleanup_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL CHECK (length(trim(actor_subject)) BETWEEN 1 AND 255),
    policy_version integer NOT NULL CHECK (policy_version > 0),
    retention_after_expiry_seconds integer NOT NULL
        CHECK (retention_after_expiry_seconds >= 0),
    cutoff_at timestamptz NOT NULL,
    batch_size integer NOT NULL CHECK (batch_size BETWEEN 1 AND 1000),
    deleted_count integer NOT NULL CHECK (deleted_count BETWEEN 0 AND batch_size),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (tenant_id, policy_version)
        REFERENCES nexora_private.identity_session_retention_policies(tenant_id, policy_version)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE nexora_private.identity_session_cleanup_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.identity_session_cleanup_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_identity_session_cleanup_audit_tenant_time
    ON nexora_private.identity_session_cleanup_audit(tenant_id, occurred_at DESC);

DROP TRIGGER IF EXISTS identity_session_cleanup_audit_no_update_delete
    ON nexora_private.identity_session_cleanup_audit;
CREATE TRIGGER identity_session_cleanup_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.identity_session_cleanup_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_identity_session_retention_mutation();
DROP TRIGGER IF EXISTS identity_session_cleanup_audit_no_truncate
    ON nexora_private.identity_session_cleanup_audit;
CREATE TRIGGER identity_session_cleanup_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.identity_session_cleanup_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_identity_session_retention_mutation();

CREATE OR REPLACE FUNCTION nexora_private.purge_expired_verified_token_sessions(
    p_batch_size integer DEFAULT 250
)
RETURNS integer
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_tenant_text text;
    v_tenant uuid;
    v_actor text;
    v_policy nexora_private.identity_session_retention_policies%ROWTYPE;
    v_cutoff timestamptz;
    v_deleted integer := 0;
    v_nonce uuid;
    v_key_id text;
BEGIN
    v_tenant_text := nexora_private.current_tenant_id();
    v_actor := nexora_private.current_subject_id();
    IF v_tenant_text IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:cleanup') THEN
        RAISE EXCEPTION 'signed tenant session-cleanup authority is required'
            USING ERRCODE='42501';
    END IF;
    IF v_tenant_text !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        RAISE EXCEPTION 'session cleanup tenant context is not a UUID'
            USING ERRCODE='22023';
    END IF;
    v_tenant := v_tenant_text::uuid;
    IF p_batch_size IS NULL OR p_batch_size < 1 OR p_batch_size > 1000 THEN
        RAISE EXCEPTION 'session cleanup batch size must be between 1 and 1000'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_policy
      FROM nexora_private.identity_session_retention_policies
     WHERE tenant_id=v_tenant
     ORDER BY policy_version DESC
     LIMIT 1
     FOR SHARE;
    IF NOT FOUND OR NOT v_policy.enabled
       OR v_policy.approved_by IS NULL
       OR v_policy.approval_evidence_sha256 IS NULL
       OR v_policy.approved_at IS NULL
       OR v_policy.approved_at > clock_timestamp() THEN
        RAISE EXCEPTION 'a current independently approved session retention policy is required'
            USING ERRCODE='42501';
    END IF;

    v_cutoff := clock_timestamp()
        - make_interval(secs => v_policy.retention_after_expiry_seconds);

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    WITH candidates AS (
        SELECT session.issuer, session.token_id_sha256, session.tenant_id
          FROM nexora_private.verified_token_sessions AS session
         WHERE session.tenant_id=v_tenant
           AND session.expires_at <= v_cutoff
         ORDER BY session.expires_at, session.issuer, session.token_id_sha256
         LIMIT p_batch_size
         FOR UPDATE SKIP LOCKED
    ),
    removed AS (
        DELETE FROM nexora_private.verified_token_sessions AS session
         USING candidates
         WHERE session.issuer=candidates.issuer
           AND session.token_id_sha256=candidates.token_id_sha256
           AND session.tenant_id=candidates.tenant_id
        RETURNING 1
    )
    SELECT count(*)::integer INTO v_deleted FROM removed;

    INSERT INTO nexora_private.identity_session_cleanup_audit(
        tenant_id, actor_subject, policy_version, retention_after_expiry_seconds,
        cutoff_at, batch_size, deleted_count, context_nonce, context_key_id
    ) VALUES (
        v_tenant, v_actor, v_policy.policy_version,
        v_policy.retention_after_expiry_seconds, v_cutoff,
        p_batch_size, v_deleted, v_nonce, v_key_id
    );
    RETURN v_deleted;
END
$function$;
ALTER FUNCTION nexora_private.purge_expired_verified_token_sessions(integer)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.purge_expired_verified_token_sessions(integer)
    FROM PUBLIC, nexora_runtime, nexora_api_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.purge_expired_verified_token_sessions(integer)
    TO nexora_operations_runtime;

COMMENT ON TABLE nexora_private.identity_session_retention_policies IS
    'Append-only, externally approved per-tenant retention policy. No active policy exists by default; do not invent jurisdictional retention periods.';
COMMENT ON FUNCTION nexora_private.purge_expired_verified_token_sessions(integer) IS
    'Bounded tenant-scoped cleanup of expired verified sessions only. Requires signed operations scope and an independently approved current policy. Does not purge revocation or membership audit evidence.';
