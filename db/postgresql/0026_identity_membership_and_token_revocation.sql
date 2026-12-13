-- NEXORA migration 0026: trusted identity membership scopes and JWT revocation.
-- Membership reads remain tenant-scoped through the signed transaction context.
-- Revocation records are private, append-only, and queried only through a narrow function.

ALTER TABLE nexora.tenant_memberships
    ADD COLUMN IF NOT EXISTS scopes text[] NOT NULL DEFAULT '{}'::text[];

ALTER TABLE nexora.tenant_memberships
    DROP CONSTRAINT IF EXISTS tenant_memberships_scopes_count_check;
ALTER TABLE nexora.tenant_memberships
    ADD CONSTRAINT tenant_memberships_scopes_count_check
    CHECK (cardinality(scopes) <= 128);

GRANT USAGE ON SCHEMA nexora TO nexora_api_runtime;
GRANT SELECT ON nexora.tenant_memberships TO nexora_api_runtime;

CREATE TABLE IF NOT EXISTS nexora_private.revoked_tokens (
    issuer text NOT NULL CHECK (length(trim(issuer)) BETWEEN 1 AND 512),
    token_id_sha256 char(64) NOT NULL
        CHECK (token_id_sha256 ~ '^[0-9a-f]{64}$'),
    revoked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    revoked_by text NOT NULL CHECK (length(trim(revoked_by)) BETWEEN 1 AND 255),
    reason text NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 500),
    PRIMARY KEY (issuer,token_id_sha256),
    CHECK (expires_at > revoked_at)
);
ALTER TABLE nexora_private.revoked_tokens OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.revoked_tokens
    FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.is_token_revoked(
    p_issuer text,
    p_token_id_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL
       OR p_token_id_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid token revocation lookup'
            USING ERRCODE='22023';
    END IF;
    RETURN EXISTS (
        SELECT 1 FROM nexora_private.revoked_tokens AS revoked
         WHERE revoked.issuer=p_issuer
           AND revoked.token_id_sha256=p_token_id_sha256
           AND revoked.expires_at > clock_timestamp()
    );
END
$function$;
ALTER FUNCTION nexora_private.is_token_revoked(text,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.is_token_revoked(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.is_token_revoked(text,text)
    TO nexora_api_runtime;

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
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_actor text;
BEGIN
    v_actor := nexora_private.current_subject_id();
    IF nexora_private.current_tenant_id() IS NULL
       OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:revoke') THEN
        RAISE EXCEPTION 'authorized tenant session-revocation scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_issuer IS NULL OR length(trim(p_issuer)) NOT BETWEEN 1 AND 512
       OR p_token_id_sha256 IS NULL
       OR p_token_id_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 500 THEN
        RAISE EXCEPTION 'invalid token revocation record'
            USING ERRCODE='22023';
    END IF;

    INSERT INTO nexora_private.revoked_tokens(
        issuer,token_id_sha256,expires_at,revoked_by,reason
    ) VALUES (
        p_issuer,p_token_id_sha256,p_expires_at,v_actor,p_reason
    ) ON CONFLICT (issuer,token_id_sha256) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.revoke_token(text,text,timestamptz,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_revoked_token_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'token revocation evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_revoked_token_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS revoked_tokens_no_update_delete
    ON nexora_private.revoked_tokens;
CREATE TRIGGER revoked_tokens_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.revoked_tokens
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_revoked_token_mutation();

DROP TRIGGER IF EXISTS revoked_tokens_no_truncate
    ON nexora_private.revoked_tokens;
CREATE TRIGGER revoked_tokens_no_truncate
BEFORE TRUNCATE ON nexora_private.revoked_tokens
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_revoked_token_mutation();
