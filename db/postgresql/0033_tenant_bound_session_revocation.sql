-- NEXORA migration 0033: tenant-bound session registration and revocation.
-- Existing issuer/token-digest revocations remain global deny entries for backward safety.
-- New tenant revocation requires a previously registered, verified session and an
-- active tenant membership. No tenant API can create a global revocation.

-- SECURITY DEFINER identity functions read only the tenant membership row
-- visible under the already-verified transaction context.
GRANT USAGE ON SCHEMA nexora TO nexora_security_owner;
GRANT SELECT ON nexora.tenant_memberships TO nexora_security_owner;

CREATE TABLE IF NOT EXISTS nexora_private.verified_token_sessions (
    issuer text NOT NULL CHECK (length(trim(issuer)) BETWEEN 1 AND 512),
    token_id_sha256 char(64) NOT NULL CHECK (token_id_sha256 ~ '^[0-9a-f]{64}$'),
    tenant_id uuid NOT NULL,
    subject_id text NOT NULL CHECK (length(trim(subject_id)) BETWEEN 1 AND 255),
    expires_at timestamptz NOT NULL,
    first_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (issuer, token_id_sha256, tenant_id)
);
ALTER TABLE nexora_private.verified_token_sessions OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.verified_token_sessions
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

CREATE INDEX IF NOT EXISTS verified_token_sessions_subject_idx
    ON nexora_private.verified_token_sessions(tenant_id, subject_id, expires_at);

CREATE TABLE IF NOT EXISTS nexora_private.tenant_revoked_tokens (
    issuer text NOT NULL CHECK (length(trim(issuer)) BETWEEN 1 AND 512),
    token_id_sha256 char(64) NOT NULL CHECK (token_id_sha256 ~ '^[0-9a-f]{64}$'),
    tenant_id uuid NOT NULL,
    target_subject text NOT NULL CHECK (length(trim(target_subject)) BETWEEN 1 AND 255),
    revoked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    revoked_by text NOT NULL CHECK (length(trim(revoked_by)) BETWEEN 1 AND 255),
    reason_code text NOT NULL CHECK (reason_code IN ('user_request','security_incident','offboarding','compliance')),
    correlation_id uuid NOT NULL,
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}    CHECK (expires_at > revoked_at)
);
ALTER TABLE nexora_private.tenant_revoked_tokens OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_revoked_tokens
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text,
    p_token_id_sha256 text,
    p_subject text,
    p_expires_at timestamptz
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid;
    v_subject text;
    v_active boolean;
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS membership
            WHERE membership.tenant_id = v_tenant
              AND membership.subject_id = v_subject
              AND membership.status = 'active'
       ) THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp() THEN
        RAISE EXCEPTION 'invalid verified token session'
            USING ERRCODE='22023';
    END IF;

    INSERT INTO nexora_private.verified_token_sessions(
        issuer, token_id_sha256, tenant_id, subject_id, expires_at
    ) VALUES (p_issuer, p_token_id_sha256, v_tenant, v_subject, p_expires_at)
    ON CONFLICT (issuer, token_id_sha256, tenant_id)
    DO UPDATE SET last_seen_at = clock_timestamp()
      WHERE nexora_private.verified_token_sessions.subject_id = EXCLUDED.subject_id
        AND nexora_private.verified_token_sessions.expires_at = EXCLUDED.expires_at;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'verified token session identity conflicts with existing registry entry'
            USING ERRCODE='23505';
    END IF;

    RETURN EXISTS (
        SELECT 1 FROM nexora_private.revoked_tokens AS global_revocation
         WHERE global_revocation.issuer = p_issuer
           AND global_revocation.token_id_sha256 = p_token_id_sha256
           AND global_revocation.expires_at > clock_timestamp()
    ) OR EXISTS (
        SELECT 1 FROM nexora_private.tenant_revoked_tokens AS tenant_revocation
         WHERE tenant_revocation.issuer = p_issuer
           AND tenant_revocation.token_id_sha256 = p_token_id_sha256
           AND tenant_revocation.tenant_id = v_tenant
           AND tenant_revocation.expires_at > clock_timestamp()
    );
END
$function$;
ALTER FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    TO nexora_api_runtime;

-- Runtime code must use the tenant-bound registration function; the old
-- issuer-wide lookup is retained only as an internal legacy deny check.
REVOKE EXECUTE ON FUNCTION nexora_private.is_token_revoked(text,text)
    FROM nexora_api_runtime;

DROP FUNCTION IF EXISTS nexora_private.revoke_token(text,text,timestamptz,text);
CREATE FUNCTION nexora_private.revoke_token(
    p_issuer text,
    p_token_id_sha256 text,
    p_expires_at timestamptz,
    p_reason_code text,
    p_correlation_id uuid
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_actor text;
    v_tenant uuid;
    v_target_subject text;
    v_session_expires_at timestamptz;
    v_context_nonce uuid;
    v_context_key_id text;
BEGIN
    v_actor := nexora_private.current_subject_id();
    v_tenant := nexora_private.current_tenant_id()::uuid;
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:revoke')
       OR NOT nexora_private.current_has_scope('identity:session:revoke:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS actor_membership
            WHERE actor_membership.tenant_id = v_tenant
              AND actor_membership.subject_id = v_actor
              AND actor_membership.status = 'active'
              AND actor_membership.role_code = 'tenant_admin'
              AND 'identity:session:revoke' = ANY(actor_membership.scopes)
       ) THEN
        RAISE EXCEPTION 'active tenant administrator with session-revocation scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL
       OR p_reason_code NOT IN ('user_request','security_incident','offboarding','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid token revocation record'
            USING ERRCODE='22023';
    END IF;

    SELECT session.subject_id, session.expires_at
      INTO v_target_subject, v_session_expires_at
      FROM nexora_private.verified_token_sessions AS session
     WHERE session.issuer = p_issuer
       AND session.token_id_sha256 = p_token_id_sha256
       AND session.tenant_id = v_tenant
     FOR UPDATE;
    IF NOT FOUND OR v_target_subject IS NULL
       OR v_session_expires_at IS DISTINCT FROM p_expires_at THEN
        RAISE EXCEPTION 'target session is not registered in the actor tenant'
            USING ERRCODE='42501';
    END IF;

    SELECT context.nonce, context.key_id
      INTO v_context_nonce, v_context_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_context_nonce IS NULL OR v_context_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer, token_id_sha256, tenant_id, target_subject,
        expires_at, revoked_by, reason_code, correlation_id, context_nonce, context_key_id
    ) VALUES (
        p_issuer, p_token_id_sha256, v_tenant, v_target_subject,
        v_session_expires_at, v_actor, p_reason_code, p_correlation_id, v_context_nonce, v_context_key_id
    ) ON CONFLICT (issuer, token_id_sha256, tenant_id) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.revoke_token(text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_tenant_revocation_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'tenant token revocation evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_tenant_revocation_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_update_delete
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.tenant_revoked_tokens
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_truncate
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_truncate
BEFORE TRUNCATE ON nexora_private.tenant_revoked_tokens
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();
),
    PRIMARY KEY (issuer, token_id_sha256, tenant_id),
    CHECK (expires_at > revoked_at)
);
ALTER TABLE nexora_private.tenant_revoked_tokens OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_revoked_tokens
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text,
    p_token_id_sha256 text,
    p_subject text,
    p_expires_at timestamptz
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid;
    v_subject text;
    v_active boolean;
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS membership
            WHERE membership.tenant_id = v_tenant
              AND membership.subject_id = v_subject
              AND membership.status = 'active'
       ) THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp() THEN
        RAISE EXCEPTION 'invalid verified token session'
            USING ERRCODE='22023';
    END IF;

    INSERT INTO nexora_private.verified_token_sessions(
        issuer, token_id_sha256, tenant_id, subject_id, expires_at
    ) VALUES (p_issuer, p_token_id_sha256, v_tenant, v_subject, p_expires_at)
    ON CONFLICT (issuer, token_id_sha256, tenant_id)
    DO UPDATE SET last_seen_at = clock_timestamp()
      WHERE nexora_private.verified_token_sessions.subject_id = EXCLUDED.subject_id
        AND nexora_private.verified_token_sessions.expires_at = EXCLUDED.expires_at;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'verified token session identity conflicts with existing registry entry'
            USING ERRCODE='23505';
    END IF;

    RETURN EXISTS (
        SELECT 1 FROM nexora_private.revoked_tokens AS global_revocation
         WHERE global_revocation.issuer = p_issuer
           AND global_revocation.token_id_sha256 = p_token_id_sha256
           AND global_revocation.expires_at > clock_timestamp()
    ) OR EXISTS (
        SELECT 1 FROM nexora_private.tenant_revoked_tokens AS tenant_revocation
         WHERE tenant_revocation.issuer = p_issuer
           AND tenant_revocation.token_id_sha256 = p_token_id_sha256
           AND tenant_revocation.tenant_id = v_tenant
           AND tenant_revocation.expires_at > clock_timestamp()
    );
END
$function$;
ALTER FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    TO nexora_api_runtime;

-- Runtime code must use the tenant-bound registration function; the old
-- issuer-wide lookup is retained only as an internal legacy deny check.
REVOKE EXECUTE ON FUNCTION nexora_private.is_token_revoked(text,text)
    FROM nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.revoke_token(
    p_issuer text,
    p_token_id_sha256 text,
    p_expires_at timestamptz,
    p_reason text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_actor text;
    v_tenant uuid;
    v_target_subject text;
    v_session_expires_at timestamptz;
BEGIN
    v_actor := nexora_private.current_subject_id();
    v_tenant := nexora_private.current_tenant_id()::uuid;
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:revoke')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS actor_membership
            WHERE actor_membership.tenant_id = v_tenant
              AND actor_membership.subject_id = v_actor
              AND actor_membership.status = 'active'
              AND actor_membership.role_code = 'tenant_admin'
              AND 'identity:session:revoke' = ANY(actor_membership.scopes)
       ) THEN
        RAISE EXCEPTION 'active tenant administrator with session-revocation scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid token revocation record'
            USING ERRCODE='22023';
    END IF;

    SELECT session.subject_id, session.expires_at
      INTO v_target_subject, v_session_expires_at
      FROM nexora_private.verified_token_sessions AS session
     WHERE session.issuer = p_issuer
       AND session.token_id_sha256 = p_token_id_sha256
       AND session.tenant_id = v_tenant
     FOR UPDATE;
    IF NOT FOUND OR v_target_subject IS NULL
       OR v_session_expires_at IS DISTINCT FROM p_expires_at THEN
        RAISE EXCEPTION 'target session is not registered in the actor tenant'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer, token_id_sha256, tenant_id, target_subject,
        expires_at, revoked_by, reason
    ) VALUES (
        p_issuer, p_token_id_sha256, v_tenant, v_target_subject,
        v_session_expires_at, v_actor, p_reason
    ) ON CONFLICT (issuer, token_id_sha256, tenant_id) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_tenant_revocation_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'tenant token revocation evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_tenant_revocation_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_update_delete
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.tenant_revoked_tokens
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_truncate
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_truncate
BEFORE TRUNCATE ON nexora_private.tenant_revoked_tokens
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();
),
    CHECK (expires_at > revoked_at)
);
ALTER TABLE nexora_private.tenant_revoked_tokens OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_revoked_tokens
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text,
    p_token_id_sha256 text,
    p_subject text,
    p_expires_at timestamptz
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid;
    v_subject text;
    v_active boolean;
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS membership
            WHERE membership.tenant_id = v_tenant
              AND membership.subject_id = v_subject
              AND membership.status = 'active'
       ) THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp() THEN
        RAISE EXCEPTION 'invalid verified token session'
            USING ERRCODE='22023';
    END IF;

    INSERT INTO nexora_private.verified_token_sessions(
        issuer, token_id_sha256, tenant_id, subject_id, expires_at
    ) VALUES (p_issuer, p_token_id_sha256, v_tenant, v_subject, p_expires_at)
    ON CONFLICT (issuer, token_id_sha256, tenant_id)
    DO UPDATE SET last_seen_at = clock_timestamp()
      WHERE nexora_private.verified_token_sessions.subject_id = EXCLUDED.subject_id
        AND nexora_private.verified_token_sessions.expires_at = EXCLUDED.expires_at;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'verified token session identity conflicts with existing registry entry'
            USING ERRCODE='23505';
    END IF;

    RETURN EXISTS (
        SELECT 1 FROM nexora_private.revoked_tokens AS global_revocation
         WHERE global_revocation.issuer = p_issuer
           AND global_revocation.token_id_sha256 = p_token_id_sha256
           AND global_revocation.expires_at > clock_timestamp()
    ) OR EXISTS (
        SELECT 1 FROM nexora_private.tenant_revoked_tokens AS tenant_revocation
         WHERE tenant_revocation.issuer = p_issuer
           AND tenant_revocation.token_id_sha256 = p_token_id_sha256
           AND tenant_revocation.tenant_id = v_tenant
           AND tenant_revocation.expires_at > clock_timestamp()
    );
END
$function$;
ALTER FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    TO nexora_api_runtime;

-- Runtime code must use the tenant-bound registration function; the old
-- issuer-wide lookup is retained only as an internal legacy deny check.
REVOKE EXECUTE ON FUNCTION nexora_private.is_token_revoked(text,text)
    FROM nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.revoke_token(
    p_issuer text,
    p_token_id_sha256 text,
    p_expires_at timestamptz,
    p_reason text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_actor text;
    v_tenant uuid;
    v_target_subject text;
    v_session_expires_at timestamptz;
    v_context_nonce uuid;
    v_context_key_id text;
BEGIN
    v_actor := nexora_private.current_subject_id();
    v_tenant := nexora_private.current_tenant_id()::uuid;
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:revoke')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS actor_membership
            WHERE actor_membership.tenant_id = v_tenant
              AND actor_membership.subject_id = v_actor
              AND actor_membership.status = 'active'
              AND actor_membership.role_code = 'tenant_admin'
              AND 'identity:session:revoke' = ANY(actor_membership.scopes)
       ) THEN
        RAISE EXCEPTION 'active tenant administrator with session-revocation scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid token revocation record'
            USING ERRCODE='22023';
    END IF;

    SELECT session.subject_id, session.expires_at
      INTO v_target_subject, v_session_expires_at
      FROM nexora_private.verified_token_sessions AS session
     WHERE session.issuer = p_issuer
       AND session.token_id_sha256 = p_token_id_sha256
       AND session.tenant_id = v_tenant
     FOR UPDATE;
    IF NOT FOUND OR v_target_subject IS NULL
       OR v_session_expires_at IS DISTINCT FROM p_expires_at THEN
        RAISE EXCEPTION 'target session is not registered in the actor tenant'
            USING ERRCODE='42501';
    END IF;

    SELECT context.nonce, context.key_id
      INTO v_context_nonce, v_context_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_context_nonce IS NULL OR v_context_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer, token_id_sha256, tenant_id, target_subject,
        expires_at, revoked_by, reason, context_nonce, context_key_id
    ) VALUES (
        p_issuer, p_token_id_sha256, v_tenant, v_target_subject,
        v_session_expires_at, v_actor, p_reason, v_context_nonce, v_context_key_id
    ) ON CONFLICT (issuer, token_id_sha256, tenant_id) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_tenant_revocation_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'tenant token revocation evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_tenant_revocation_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_update_delete
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.tenant_revoked_tokens
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_truncate
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_truncate
BEFORE TRUNCATE ON nexora_private.tenant_revoked_tokens
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();
),
    PRIMARY KEY (issuer, token_id_sha256, tenant_id),
    CHECK (expires_at > revoked_at)
);
ALTER TABLE nexora_private.tenant_revoked_tokens OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_revoked_tokens
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text,
    p_token_id_sha256 text,
    p_subject text,
    p_expires_at timestamptz
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid;
    v_subject text;
    v_active boolean;
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS membership
            WHERE membership.tenant_id = v_tenant
              AND membership.subject_id = v_subject
              AND membership.status = 'active'
       ) THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp() THEN
        RAISE EXCEPTION 'invalid verified token session'
            USING ERRCODE='22023';
    END IF;

    INSERT INTO nexora_private.verified_token_sessions(
        issuer, token_id_sha256, tenant_id, subject_id, expires_at
    ) VALUES (p_issuer, p_token_id_sha256, v_tenant, v_subject, p_expires_at)
    ON CONFLICT (issuer, token_id_sha256, tenant_id)
    DO UPDATE SET last_seen_at = clock_timestamp()
      WHERE nexora_private.verified_token_sessions.subject_id = EXCLUDED.subject_id
        AND nexora_private.verified_token_sessions.expires_at = EXCLUDED.expires_at;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'verified token session identity conflicts with existing registry entry'
            USING ERRCODE='23505';
    END IF;

    RETURN EXISTS (
        SELECT 1 FROM nexora_private.revoked_tokens AS global_revocation
         WHERE global_revocation.issuer = p_issuer
           AND global_revocation.token_id_sha256 = p_token_id_sha256
           AND global_revocation.expires_at > clock_timestamp()
    ) OR EXISTS (
        SELECT 1 FROM nexora_private.tenant_revoked_tokens AS tenant_revocation
         WHERE tenant_revocation.issuer = p_issuer
           AND tenant_revocation.token_id_sha256 = p_token_id_sha256
           AND tenant_revocation.tenant_id = v_tenant
           AND tenant_revocation.expires_at > clock_timestamp()
    );
END
$function$;
ALTER FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.register_verified_token_session(text,text,text,timestamptz)
    TO nexora_api_runtime;

-- Runtime code must use the tenant-bound registration function; the old
-- issuer-wide lookup is retained only as an internal legacy deny check.
REVOKE EXECUTE ON FUNCTION nexora_private.is_token_revoked(text,text)
    FROM nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.revoke_token(
    p_issuer text,
    p_token_id_sha256 text,
    p_expires_at timestamptz,
    p_reason text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_actor text;
    v_tenant uuid;
    v_target_subject text;
    v_session_expires_at timestamptz;
BEGIN
    v_actor := nexora_private.current_subject_id();
    v_tenant := nexora_private.current_tenant_id()::uuid;
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:revoke')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships AS actor_membership
            WHERE actor_membership.tenant_id = v_tenant
              AND actor_membership.subject_id = v_actor
              AND actor_membership.status = 'active'
              AND actor_membership.role_code = 'tenant_admin'
              AND 'identity:session:revoke' = ANY(actor_membership.scopes)
       ) THEN
        RAISE EXCEPTION 'active tenant administrator with session-revocation scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid token revocation record'
            USING ERRCODE='22023';
    END IF;

    SELECT session.subject_id, session.expires_at
      INTO v_target_subject, v_session_expires_at
      FROM nexora_private.verified_token_sessions AS session
     WHERE session.issuer = p_issuer
       AND session.token_id_sha256 = p_token_id_sha256
       AND session.tenant_id = v_tenant
     FOR UPDATE;
    IF NOT FOUND OR v_target_subject IS NULL
       OR v_session_expires_at IS DISTINCT FROM p_expires_at THEN
        RAISE EXCEPTION 'target session is not registered in the actor tenant'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer, token_id_sha256, tenant_id, target_subject,
        expires_at, revoked_by, reason
    ) VALUES (
        p_issuer, p_token_id_sha256, v_tenant, v_target_subject,
        v_session_expires_at, v_actor, p_reason
    ) ON CONFLICT (issuer, token_id_sha256, tenant_id) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_tenant_revocation_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'tenant token revocation evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_tenant_revocation_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_update_delete
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.tenant_revoked_tokens
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();

DROP TRIGGER IF EXISTS tenant_revoked_tokens_no_truncate
    ON nexora_private.tenant_revoked_tokens;
CREATE TRIGGER tenant_revoked_tokens_no_truncate
BEFORE TRUNCATE ON nexora_private.tenant_revoked_tokens
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_tenant_revocation_mutation();
