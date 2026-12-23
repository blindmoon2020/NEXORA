-- NEXORA migration 0034: governed tenant membership lifecycle.
-- Invitation tokens are stored as SHA-256 digests only. Tenant administrators
-- cannot grant privileged roles without a distinct MFA-authenticated approver.
-- All lifecycle writes are SECURITY DEFINER functions under signed tenant context.

ALTER TABLE nexora.tenant_memberships
    DROP CONSTRAINT IF EXISTS tenant_memberships_status_check;
ALTER TABLE nexora.tenant_memberships
    ADD CONSTRAINT tenant_memberships_status_check
    CHECK (status IN ('active', 'suspended', 'disabled'));

ALTER TABLE nexora.tenant_memberships
    ADD COLUMN IF NOT EXISTS version bigint NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD COLUMN IF NOT EXISTS suspended_at timestamptz,
    ADD COLUMN IF NOT EXISTS disabled_at timestamptz;

ALTER TABLE nexora.tenant_memberships
    DROP CONSTRAINT IF EXISTS tenant_memberships_version_positive;
ALTER TABLE nexora.tenant_memberships
    ADD CONSTRAINT tenant_memberships_version_positive CHECK (version > 0);

CREATE INDEX IF NOT EXISTS ix_tenant_memberships_lifecycle
    ON nexora.tenant_memberships(tenant_id, status, role_code, subject_id);

GRANT USAGE ON SCHEMA nexora TO nexora_security_owner;
GRANT SELECT, INSERT, UPDATE ON nexora.tenant_memberships TO nexora_security_owner;

CREATE TABLE IF NOT EXISTS nexora_private.tenant_role_policies (
    role_code text NOT NULL CHECK (
        role_code IN ('viewer', 'analyst', 'portfolio_manager', 'risk_officer', 'tenant_admin')
    ),
    policy_version integer NOT NULL CHECK (policy_version > 0),
    scopes text[] NOT NULL,
    privileged boolean NOT NULL DEFAULT false,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (role_code, policy_version),
    CHECK (cardinality(scopes) <= 128),
    CHECK (array_position(scopes, NULL) IS NULL),
    CHECK (scopes <@ ARRAY[
        'market:read','portfolio:read','portfolio:write','research:read',
        'risk:read','risk:approve','paper:submit',
        'identity:membership:read','identity:invitation:create',
        'identity:membership:approve','identity:membership:suspend',
        'identity:membership:offboard','identity:session:revoke'
    ]::text[])
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_tenant_role_policy_active
    ON nexora_private.tenant_role_policies(role_code) WHERE active;
ALTER TABLE nexora_private.tenant_role_policies OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_role_policies
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;

-- Version 1 is the initial least-privilege policy for newly provisioned
-- memberships. Existing memberships are not silently rewritten.
INSERT INTO nexora_private.tenant_role_policies
    (role_code, policy_version, scopes, privileged)
VALUES
    ('viewer', 1, ARRAY['market:read','portfolio:read'], false),
    ('analyst', 1, ARRAY['market:read','portfolio:read','research:read','risk:read'], false),
    ('portfolio_manager', 1, ARRAY['market:read','portfolio:read','portfolio:write','research:read','risk:read','paper:submit'], false),
    ('risk_officer', 1, ARRAY['market:read','portfolio:read','risk:read','risk:approve'], true),
    ('tenant_admin', 1, ARRAY[
        'market:read','portfolio:read','identity:membership:read',
        'identity:invitation:create','identity:membership:approve',
        'identity:membership:suspend','identity:membership:offboard',
        'identity:session:revoke'
    ], true)
ON CONFLICT (role_code, policy_version) DO NOTHING;

CREATE TABLE IF NOT EXISTS nexora_private.membership_invitations (
    invitation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    target_subject text NOT NULL CHECK (length(trim(target_subject)) BETWEEN 1 AND 255),
    role_code text NOT NULL,
    policy_version integer NOT NULL,
    token_sha256 char(64) NOT NULL CHECK (token_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, idempotency_key_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_idempotency_key_sha256 text, p_request_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS TABLE(invitation_id uuid, replayed boolean)
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
    v_existing_request char(64);
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64} OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT invitation_id, request_sha256
      INTO v_invitation, v_existing_request
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant
       AND idempotency_key_sha256=p_idempotency_key_sha256
     FOR UPDATE;
    IF FOUND THEN
        IF v_existing_request <> p_request_sha256 THEN
            RAISE EXCEPTION 'idempotency key was already used for a different invitation request'
                USING ERRCODE='23505';
        END IF;
        RETURN QUERY SELECT v_invitation, true;
        RETURN;
    END IF;

    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        idempotency_key_sha256,request_sha256,created_by,expires_at,
        approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        p_idempotency_key_sha256,p_request_sha256,v_actor,p_expires_at,
        v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,
            'idempotency_key_sha256',p_idempotency_key_sha256,
            'request_sha256',p_request_sha256,'expires_at',p_expires_at
        )
    );
    RETURN QUERY SELECT v_invitation, false;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    idempotency_key_sha256 char(64) NOT NULL CHECK (idempotency_key_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    request_sha256 char(64) NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    created_by text NOT NULL CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;

       OR p_idempotency_key_sha256 IS NULL OR p_idempotency_key_sha256 !~ '^[0-9a-f]{64} OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    idempotency_key_sha256 char(64) NOT NULL CHECK (idempotency_key_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    request_sha256 char(64) NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    created_by text NOT NULL CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;

       OR p_request_sha256 IS NULL OR p_request_sha256 !~ '^[0-9a-f]{64} OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    idempotency_key_sha256 char(64) NOT NULL CHECK (idempotency_key_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    request_sha256 char(64) NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    created_by text NOT NULL CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;

       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    idempotency_key_sha256 char(64) NOT NULL CHECK (idempotency_key_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    request_sha256 char(64) NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64} CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
),
    created_by text NOT NULL CHECK (length(trim(created_by)) BETWEEN 1 AND 255),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'consumed', 'revoked', 'expired')),
    approval_required boolean NOT NULL,
    approved_by text,
    approved_at timestamptz,
    consumed_at timestamptz,
    reason_code text NOT NULL CHECK (
        reason_code IN ('business_need','user_request','security_incident','compliance')
    ),
    correlation_id uuid NOT NULL,
    CHECK (expires_at > created_at),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL)),
    CHECK (approved_by IS NULL OR approved_by <> created_by),
    CHECK (consumed_at IS NULL OR status = 'consumed'),
    UNIQUE (tenant_id, token_sha256),
    UNIQUE (tenant_id, invitation_id, target_subject),
    FOREIGN KEY (role_code, policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code, policy_version)
);
ALTER TABLE nexora_private.membership_invitations OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_invitations
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_invitations_target
    ON nexora_private.membership_invitations(tenant_id, target_subject, expires_at)
    WHERE status = 'pending';
CREATE UNIQUE INDEX IF NOT EXISTS uq_membership_invitation_pending_target
    ON nexora_private.membership_invitations(tenant_id, target_subject)
    WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_lifecycle_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    actor_subject text NOT NULL,
    target_subject text NOT NULL,
    event_type text NOT NULL CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','membership_suspended','membership_offboarded'
    )),
    reason_code text NOT NULL,
    correlation_id uuid NOT NULL,
    membership_version bigint,
    evidence jsonb NOT NULL,
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    context_nonce uuid NOT NULL,
    context_key_id text NOT NULL CHECK (context_key_id ~ '^[A-Za-z0-9._-]{1,64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE nexora_private.membership_lifecycle_audit OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_lifecycle_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_tenant_time
    ON nexora_private.membership_lifecycle_audit(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_membership_lifecycle_audit_correlation
    ON nexora_private.membership_lifecycle_audit(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation()
RETURNS trigger LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'membership lifecycle audit is append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_update_delete
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.membership_lifecycle_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();
DROP TRIGGER IF EXISTS membership_lifecycle_audit_no_truncate
    ON nexora_private.membership_lifecycle_audit;
CREATE TRIGGER membership_lifecycle_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.membership_lifecycle_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_membership_lifecycle_audit_mutation();

CREATE OR REPLACE FUNCTION nexora_private.write_membership_lifecycle_audit(
    p_tenant uuid, p_actor text, p_target text, p_event text,
    p_reason text, p_correlation uuid, p_version bigint, p_evidence jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private
AS $function$
DECLARE
    v_nonce uuid;
    v_key_id text;
    v_hash text;
BEGIN
    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid = pg_backend_pid()
       AND context.transaction_id = pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;
    v_hash := encode(public.digest(convert_to(p_evidence::text, 'UTF8'), 'sha256'), 'hex');
    INSERT INTO nexora_private.membership_lifecycle_audit(
        tenant_id, actor_subject, target_subject, event_type, reason_code,
        correlation_id, membership_version, evidence, evidence_sha256,
        context_nonce, context_key_id
    ) VALUES (
        p_tenant, p_actor, p_target, p_event, p_reason,
        p_correlation, p_version, p_evidence, v_hash, v_nonce, v_key_id
    );
END
$function$;
ALTER FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.write_membership_lifecycle_audit(uuid,text,text,text,text,uuid,bigint,jsonb)
    FROM PUBLIC;

-- Serialize session registration against suspension/offboarding by taking a
-- shared lock on the active membership row before creating/updating the session.
CREATE OR REPLACE FUNCTION nexora_private.register_verified_token_session(
    p_issuer text, p_token_id_sha256 text, p_subject text, p_expires_at timestamptz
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
BEGIN
    v_tenant := nexora_private.current_tenant_id()::uuid;
    v_subject := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_subject IS NULL
       OR NOT nexora_private.current_has_scope('identity:session:register')
       OR p_subject IS DISTINCT FROM v_subject THEN
        RAISE EXCEPTION 'active signed tenant membership is required for session registration'
            USING ERRCODE='42501';
    END IF;

    PERFORM 1 FROM nexora.tenant_memberships AS membership
     WHERE membership.tenant_id = v_tenant
       AND membership.subject_id = v_subject
       AND membership.status = 'active'
     FOR SHARE;
    IF NOT FOUND THEN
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

CREATE OR REPLACE FUNCTION nexora_private.create_membership_invitation(
    p_target_subject text, p_role_code text, p_token_sha256 text,
    p_expires_at timestamptz, p_reason_code text, p_correlation_id uuid
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_policy_version integer;
    v_privileged boolean;
    v_invitation uuid;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:invitation:create' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_reason_code IS NULL OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'invalid membership invitation'
            USING ERRCODE='22023';
    END IF;
    SELECT policy_version, privileged INTO v_policy_version, v_privileged
      FROM nexora_private.tenant_role_policies
     WHERE role_code=p_role_code AND active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'requested role has no active server policy'
            USING ERRCODE='22023';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=p_target_subject
    ) THEN
        RAISE EXCEPTION 'membership already exists; disabled memberships require a new governed decision'
            USING ERRCODE='23505';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET status='expired'
     WHERE tenant_id=v_tenant AND target_subject=p_target_subject
       AND status='pending' AND expires_at <= clock_timestamp();
    IF EXISTS (
        SELECT 1 FROM nexora_private.membership_invitations
         WHERE tenant_id=v_tenant AND target_subject=p_target_subject
           AND status='pending' AND expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'a pending invitation already exists for this tenant subject'
            USING ERRCODE='23505';
    END IF;
    INSERT INTO nexora_private.membership_invitations(
        tenant_id,target_subject,role_code,policy_version,token_sha256,
        created_by,expires_at,approval_required,reason_code,correlation_id
    ) VALUES (
        v_tenant,p_target_subject,p_role_code,v_policy_version,p_token_sha256,
        v_actor,p_expires_at,v_privileged,p_reason_code,p_correlation_id
    ) RETURNING invitation_id INTO v_invitation;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,'invitation_created',p_reason_code,
        p_correlation_id,NULL,jsonb_build_object(
            'invitation_id',v_invitation,'role_code',p_role_code,
            'policy_version',v_policy_version,'approval_required',v_privileged,
            'token_sha256',p_token_sha256,'expires_at',p_expires_at
        )
    );
    RETURN v_invitation;
END
$function$;
ALTER FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.create_membership_invitation(text,text,text,timestamptz,text,uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_invitation(p_invitation_id uuid)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND 'identity:membership:approve' = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator approval is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.status <> 'pending'
       OR NOT v_invitation.approval_required
       OR v_invitation.approved_at IS NOT NULL
       OR v_invitation.expires_at <= clock_timestamp()
       OR v_invitation.created_by = v_actor THEN
        RAISE EXCEPTION 'invitation is not eligible for independent approval'
            USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations
       SET approved_by=v_actor, approved_at=clock_timestamp()
     WHERE invitation_id=p_invitation_id AND tenant_id=v_tenant
       AND approved_at IS NULL;
    IF NOT FOUND THEN RETURN false; END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_invitation.target_subject,'invitation_approved',
        v_invitation.reason_code,v_invitation.correlation_id,NULL,
        jsonb_build_object('invitation_id',p_invitation_id,
                           'initiator',v_invitation.created_by,
                           'approver',v_actor,'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.approve_membership_invitation(uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_invitation(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_invitation(uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.accept_membership_invitation(p_token_sha256 text)
RETURNS text
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_scopes text[];
    v_version bigint;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:accept')
       OR p_token_sha256 IS NULL OR p_token_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'verified invitation acceptance context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation
      FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND token_sha256=p_token_sha256
     FOR UPDATE;
    IF NOT FOUND OR v_invitation.target_subject <> v_actor
       OR v_invitation.status <> 'pending'
       OR v_invitation.expires_at <= clock_timestamp()
       OR (v_invitation.approval_required AND v_invitation.approved_at IS NULL)
       OR NOT EXISTS (
           SELECT 1 FROM nexora_private.tenant_role_policies p
            WHERE p.role_code=v_invitation.role_code
              AND p.policy_version=v_invitation.policy_version AND p.active
       ) THEN
        RAISE EXCEPTION 'invitation is invalid, expired, unapproved or no longer policy-current'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND subject_id=v_actor
    ) THEN
        RAISE EXCEPTION 'membership already exists'
            USING ERRCODE='23505';
    END IF;
    SELECT scopes INTO v_scopes
      FROM nexora_private.tenant_role_policies
     WHERE role_code=v_invitation.role_code
       AND policy_version=v_invitation.policy_version AND active;
    INSERT INTO nexora.tenant_memberships(
        tenant_id,subject_id,role_code,status,scopes,version,updated_at
    ) VALUES (
        v_tenant,v_actor,v_invitation.role_code,'active',v_scopes,1,clock_timestamp()
    );
    UPDATE nexora_private.membership_invitations
       SET status='consumed',consumed_at=clock_timestamp()
     WHERE invitation_id=v_invitation.invitation_id AND tenant_id=v_tenant;
    v_version := 1;
    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,v_actor,'invitation_consumed',v_invitation.reason_code,
        v_invitation.correlation_id,v_version,
        jsonb_build_object('invitation_id',v_invitation.invitation_id,
                           'role_code',v_invitation.role_code,
                           'policy_version',v_invitation.policy_version,
                           'membership_version',v_version)
    );
    RETURN v_invitation.role_code;
END
$function$;
ALTER FUNCTION nexora_private.accept_membership_invitation(text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.accept_membership_invitation(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.accept_membership_invitation(text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.change_membership_state(
    p_target_subject text, p_expected_version bigint, p_terminal boolean,
    p_reason_code text, p_correlation_id uuid
)
RETURNS bigint
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora
AS $function$
DECLARE
    v_tenant uuid := nexora_private.current_tenant_id()::uuid;
    v_actor text := nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_new_status text;
    v_reason text;
    v_nonce uuid;
    v_key_id text;
    v_new_version bigint;
    v_revoked_count bigint := 0;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL OR v_actor=p_target_subject
       OR NOT nexora_private.current_has_scope(
            CASE WHEN p_terminal THEN 'identity:membership:offboard'
                 ELSE 'identity:membership:suspend' END)
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR NOT EXISTS (
           SELECT 1 FROM nexora.tenant_memberships m
            WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
              AND m.status='active' AND m.role_code='tenant_admin'
              AND (CASE WHEN p_terminal THEN 'identity:membership:offboard'
                        ELSE 'identity:membership:suspend' END) = ANY(m.scopes)
       ) THEN
        RAISE EXCEPTION 'MFA-authenticated tenant administrator is required'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR p_target_subject <> trim(p_target_subject)
       OR length(p_target_subject) NOT BETWEEN 1 AND 255
       OR p_terminal IS NULL OR p_expected_version IS NULL OR p_expected_version <= 0
       OR p_correlation_id IS NULL
       OR p_reason_code IS NULL
       OR (p_terminal AND p_reason_code <> 'offboarding')
       OR (NOT p_terminal AND p_reason_code <> 'security_incident') THEN
        RAISE EXCEPTION 'invalid membership state transition'
            USING ERRCODE='22023';
    END IF;
    SELECT * INTO v_target
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND OR v_target.status <> 'active'
       OR v_target.version <> p_expected_version THEN
        RAISE EXCEPTION 'membership is missing, inactive or stale'
            USING ERRCODE='40001';
    END IF;
    IF v_target.role_code='tenant_admin' AND (
        SELECT count(*) FROM nexora.tenant_memberships
         WHERE tenant_id=v_tenant AND role_code='tenant_admin' AND status='active'
    ) <= 1 THEN
        RAISE EXCEPTION 'cannot suspend or offboard the last active tenant administrator'
            USING ERRCODE='42501';
    END IF;
    v_new_status := CASE WHEN p_terminal THEN 'disabled' ELSE 'suspended' END;
    v_reason := CASE WHEN p_terminal THEN 'offboarding' ELSE 'security_incident' END;
    UPDATE nexora.tenant_memberships
       SET status=v_new_status, version=version+1, updated_at=clock_timestamp(),
           suspended_at=CASE WHEN p_terminal THEN suspended_at ELSE clock_timestamp() END,
           disabled_at=CASE WHEN p_terminal THEN clock_timestamp() ELSE disabled_at END
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     RETURNING version INTO v_new_version;

    SELECT context.nonce, context.key_id
      INTO v_nonce, v_key_id
      FROM nexora_private.tenant_contexts AS context
     WHERE context.backend_pid=pg_backend_pid()
       AND context.transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
        RAISE EXCEPTION 'signed tenant context evidence is unavailable'
            USING ERRCODE='42501';
    END IF;

    INSERT INTO nexora_private.tenant_revoked_tokens(
        issuer,token_id_sha256,tenant_id,target_subject,expires_at,
        revoked_by,reason_code,correlation_id,context_nonce,context_key_id
    )
    SELECT session.issuer,session.token_id_sha256,v_tenant,p_target_subject,
           session.expires_at,v_actor,v_reason,p_correlation_id,v_nonce,v_key_id
      FROM nexora_private.verified_token_sessions session
     WHERE session.tenant_id=v_tenant
       AND session.subject_id=p_target_subject
       AND session.expires_at > clock_timestamp()
    ON CONFLICT (issuer,token_id_sha256,tenant_id) DO NOTHING;
    GET DIAGNOSTICS v_revoked_count = ROW_COUNT;

    PERFORM nexora_private.write_membership_lifecycle_audit(
        v_tenant,v_actor,p_target_subject,
        CASE WHEN p_terminal THEN 'membership_offboarded' ELSE 'membership_suspended' END,
        p_reason_code,p_correlation_id,v_new_version,
        jsonb_build_object('prior_status','active','new_status',v_new_status,
                           'prior_version',v_target.version,'new_version',v_new_version,
                           'new_revocation_records',v_revoked_count)
    );
    RETURN v_new_version;
END
$function$;
ALTER FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.change_membership_state(text,bigint,boolean,text,uuid)
    TO nexora_api_runtime;

-- Runtime receives no direct lifecycle table privileges. All changes go through
-- the narrowly scoped signed-context functions above.
REVOKE INSERT, UPDATE, DELETE ON nexora.tenant_memberships FROM nexora_api_runtime;
