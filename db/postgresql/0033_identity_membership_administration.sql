-- NEXORA migration 0033: tenant-bound membership administration with dual control.
-- No invitation or global token-revocation route is introduced by this migration.

CREATE TABLE IF NOT EXISTS nexora_private.identity_membership_change_requests (
    request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    target_subject text NOT NULL,
    action text NOT NULL
        CHECK (action IN ('change_permissions', 'reactivate')),
    expected_role text NOT NULL
        CHECK (expected_role IN ('viewer', 'analyst', 'portfolio_manager', 'risk_officer', 'tenant_admin')),
    expected_scopes text[] NOT NULL DEFAULT '{}'::text[],
    expected_status text NOT NULL
        CHECK (expected_status IN ('active', 'disabled')),
    requested_role text
        CHECK (requested_role IS NULL OR requested_role IN ('viewer', 'analyst', 'portfolio_manager', 'risk_officer', 'tenant_admin')),
    requested_scopes text[] NOT NULL DEFAULT '{}'::text[],
    reason_code text NOT NULL
        CHECK (reason_code IN ('role_change', 'scope_change', 'reactivation', 'compliance_review', 'user_request')),
    evidence_ref_sha256 char(64)
        CHECK (evidence_ref_sha256 IS NULL OR evidence_ref_sha256 ~ '^[0-9a-f]{64}$'),
    initiator_subject text NOT NULL,
    idempotency_key text NOT NULL
        CHECK (length(trim(idempotency_key)) BETWEEN 1 AND 128),
    decision_sha256 char(64) NOT NULL
        CHECK (decision_sha256 ~ '^[0-9a-f]{64}$'),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'applied')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    approved_by text,
    approved_at timestamptz,
    applied_at timestamptz,
    approval_evidence_sha256 char(64)
        CHECK (approval_evidence_sha256 IS NULL OR approval_evidence_sha256 ~ '^[0-9a-f]{64}$'),
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, target_subject)
        REFERENCES nexora.tenant_memberships(tenant_id, subject_id),
    CHECK (length(trim(target_subject)) BETWEEN 1 AND 255),
    CHECK (length(trim(initiator_subject)) BETWEEN 1 AND 255),
    CHECK (target_subject <> initiator_subject),
    CHECK (expires_at > created_at),
    CHECK (
        (action = 'change_permissions' AND requested_role IS NOT NULL)
        OR (action = 'reactivate' AND requested_role IS NULL
            AND cardinality(requested_scopes) = 0)
    ),
    CHECK (
        (status = 'pending' AND approved_by IS NULL AND approved_at IS NULL
            AND applied_at IS NULL AND approval_evidence_sha256 IS NULL)
        OR (status = 'applied' AND approved_by IS NOT NULL AND approved_at IS NOT NULL
            AND applied_at IS NOT NULL AND approval_evidence_sha256 IS NOT NULL)
    )
);
ALTER TABLE nexora_private.identity_membership_change_requests
    OWNER TO nexora_security_owner;

CREATE TABLE IF NOT EXISTS nexora_private.identity_approval_nonces (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    nonce text NOT NULL CHECK (length(trim(nonce)) BETWEEN 1 AND 255),
    approver_subject text NOT NULL CHECK (length(trim(approver_subject)) BETWEEN 1 AND 255),
    decision_sha256 char(64) NOT NULL CHECK (decision_sha256 ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, nonce)
);
ALTER TABLE nexora_private.identity_approval_nonces
    OWNER TO nexora_security_owner;

CREATE TABLE IF NOT EXISTS nexora_private.identity_membership_audit (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    request_id uuid REFERENCES nexora_private.identity_membership_change_requests(request_id),
    actor_subject text NOT NULL CHECK (length(trim(actor_subject)) BETWEEN 1 AND 255),
    target_subject text NOT NULL CHECK (length(trim(target_subject)) BETWEEN 1 AND 255),
    event_type text NOT NULL
        CHECK (event_type IN ('change_requested', 'change_applied', 'membership_suspended')),
    action text NOT NULL
        CHECK (action IN ('change_permissions', 'reactivate', 'suspend')),
    reason_code text NOT NULL,
    decision_sha256 char(64) NOT NULL CHECK (decision_sha256 ~ '^[0-9a-f]{64}$'),
    evidence_ref_sha256 char(64)
        CHECK (evidence_ref_sha256 IS NULL OR evidence_ref_sha256 ~ '^[0-9a-f]{64}$'),
    approval_evidence_sha256 char(64)
        CHECK (approval_evidence_sha256 IS NULL OR approval_evidence_sha256 ~ '^[0-9a-f]{64}$'),
    correlation_id text NOT NULL CHECK (length(trim(correlation_id)) BETWEEN 1 AND 255),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb
);
ALTER TABLE nexora_private.identity_membership_audit
    OWNER TO nexora_security_owner;

REVOKE ALL ON nexora_private.identity_membership_change_requests,
              nexora_private.identity_approval_nonces,
              nexora_private.identity_membership_audit
    FROM PUBLIC, nexora_runtime, nexora_operations_runtime, nexora_api_runtime;
GRANT USAGE ON SCHEMA nexora TO nexora_security_owner;
GRANT USAGE ON SCHEMA nexora_private TO nexora_security_owner;
GRANT USAGE ON SCHEMA nexora_private TO nexora_api_runtime;
GRANT SELECT, UPDATE ON nexora.tenant_memberships TO nexora_security_owner;

DO $identity_admin_rls$
DECLARE
    v_table text;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'identity_membership_change_requests',
        'identity_approval_nonces',
        'identity_membership_audit'
    ]
    LOOP
        EXECUTE format('ALTER TABLE nexora_private.%I ENABLE ROW LEVEL SECURITY', v_table);
        EXECUTE format('ALTER TABLE nexora_private.%I FORCE ROW LEVEL SECURITY', v_table);
        EXECUTE format('DROP POLICY IF EXISTS identity_tenant_isolation ON nexora_private.%I', v_table);
        EXECUTE format(
            'CREATE POLICY identity_tenant_isolation ON nexora_private.%I '
            'USING (tenant_id = nexora_private.current_tenant_id()::uuid) '
            'WITH CHECK (tenant_id = nexora_private.current_tenant_id()::uuid)',
            v_table
        );
    END LOOP;
END
$identity_admin_rls$;

CREATE OR REPLACE FUNCTION nexora_private.reject_identity_admin_evidence_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    RAISE EXCEPTION 'identity approval and audit evidence is append-only'
        USING ERRCODE='42501';
END
$function$;
ALTER FUNCTION nexora_private.reject_identity_admin_evidence_mutation() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.reject_identity_admin_evidence_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS identity_approval_nonces_no_update_delete
    ON nexora_private.identity_approval_nonces;
CREATE TRIGGER identity_approval_nonces_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.identity_approval_nonces
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_identity_admin_evidence_mutation();
DROP TRIGGER IF EXISTS identity_approval_nonces_no_truncate
    ON nexora_private.identity_approval_nonces;
CREATE TRIGGER identity_approval_nonces_no_truncate
BEFORE TRUNCATE ON nexora_private.identity_approval_nonces
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_identity_admin_evidence_mutation();

DROP TRIGGER IF EXISTS identity_membership_audit_no_update_delete
    ON nexora_private.identity_membership_audit;
CREATE TRIGGER identity_membership_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora_private.identity_membership_audit
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_identity_admin_evidence_mutation();
DROP TRIGGER IF EXISTS identity_membership_audit_no_truncate
    ON nexora_private.identity_membership_audit;
CREATE TRIGGER identity_membership_audit_no_truncate
BEFORE TRUNCATE ON nexora_private.identity_membership_audit
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_identity_admin_evidence_mutation();

CREATE OR REPLACE FUNCTION nexora_private.guard_identity_membership_request_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora_private
AS $function$
BEGIN
    IF ROW(
        NEW.request_id,NEW.tenant_id,NEW.target_subject,NEW.action,
        NEW.expected_role,NEW.expected_scopes,NEW.expected_status,
        NEW.requested_role,NEW.requested_scopes,NEW.reason_code,
        NEW.evidence_ref_sha256,NEW.initiator_subject,NEW.idempotency_key,
        NEW.decision_sha256,NEW.created_at,NEW.expires_at
    ) IS DISTINCT FROM ROW(
        OLD.request_id,OLD.tenant_id,OLD.target_subject,OLD.action,
        OLD.expected_role,OLD.expected_scopes,OLD.expected_status,
        OLD.requested_role,OLD.requested_scopes,OLD.reason_code,
        OLD.evidence_ref_sha256,OLD.initiator_subject,OLD.idempotency_key,
        OLD.decision_sha256,OLD.created_at,OLD.expires_at
    ) THEN
        RAISE EXCEPTION 'identity membership request decision fields are immutable'
            USING ERRCODE='42501';
    END IF;
    IF OLD.status <> 'pending' OR NEW.status <> 'applied'
       OR NEW.approved_by IS NULL OR NEW.approved_at IS NULL
       OR NEW.applied_at IS NULL OR NEW.approval_evidence_sha256 IS NULL THEN
        RAISE EXCEPTION 'invalid identity membership request state transition'
            USING ERRCODE='42501';
    END IF;
    RETURN NEW;
END
$function$;
ALTER FUNCTION nexora_private.guard_identity_membership_request_update() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.guard_identity_membership_request_update() FROM PUBLIC;
DROP TRIGGER IF EXISTS identity_membership_requests_guard_update
    ON nexora_private.identity_membership_change_requests;
CREATE TRIGGER identity_membership_requests_guard_update
BEFORE UPDATE ON nexora_private.identity_membership_change_requests
FOR EACH ROW EXECUTE FUNCTION nexora_private.guard_identity_membership_request_update();

DROP TRIGGER IF EXISTS identity_membership_requests_no_delete
    ON nexora_private.identity_membership_change_requests;
CREATE TRIGGER identity_membership_requests_no_delete
BEFORE DELETE ON nexora_private.identity_membership_change_requests
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_identity_admin_evidence_mutation();
DROP TRIGGER IF EXISTS identity_membership_requests_no_truncate
    ON nexora_private.identity_membership_change_requests;
CREATE TRIGGER identity_membership_requests_no_truncate
BEFORE TRUNCATE ON nexora_private.identity_membership_change_requests
FOR EACH STATEMENT EXECUTE FUNCTION nexora_private.reject_identity_admin_evidence_mutation();

CREATE OR REPLACE FUNCTION nexora_private.request_identity_membership_change(
    p_target_subject text,
    p_action text,
    p_expected_role text,
    p_expected_scopes text[],
    p_expected_status text,
    p_requested_role text,
    p_requested_scopes text[],
    p_reason_code text,
    p_evidence_ref_sha256 text,
    p_idempotency_key text,
    p_decision_sha256 text,
    p_expires_at timestamptz
)
RETURNS uuid
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_status text;
    v_actor_scopes text[];
    v_current_role text;
    v_current_scopes text[];
    v_current_status text;
    v_request_id uuid;
    v_existing_hash char(64);
    v_expected_scopes text[];
    v_requested_scopes text[];
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:request') THEN
        RAISE EXCEPTION 'signed identity:membership:request context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,status,scopes INTO v_actor_role,v_actor_status,v_actor_scopes
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor
     FOR SHARE;
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR v_actor_status IS DISTINCT FROM 'active'
       OR NOT ('identity:membership:request' = ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))) THEN
        RAISE EXCEPTION 'active tenant administrator is required'
            USING ERRCODE='42501';
    END IF;

    IF p_target_subject IS NULL OR length(trim(p_target_subject)) NOT BETWEEN 1 AND 255
       OR p_target_subject <> trim(p_target_subject) OR p_target_subject=v_actor THEN
        RAISE EXCEPTION 'invalid identity change target'
            USING ERRCODE='22023';
    END IF;
    IF p_action NOT IN ('change_permissions','reactivate')
       OR p_expected_role NOT IN ('viewer','analyst','portfolio_manager','risk_officer','tenant_admin')
       OR p_expected_status NOT IN ('active','disabled') THEN
        RAISE EXCEPTION 'invalid identity change action or expected state'
            USING ERRCODE='22023';
    END IF;
    IF p_reason_code NOT IN ('role_change','scope_change','reactivation','compliance_review','user_request')
       OR p_idempotency_key IS NULL OR length(trim(p_idempotency_key)) NOT BETWEEN 1 AND 128
       OR p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$'
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_expires_at > clock_timestamp() + interval '24 hours 1 minute' THEN
        RAISE EXCEPTION 'invalid identity change request metadata'
            USING ERRCODE='22023';
    END IF;
    IF p_evidence_ref_sha256 IS NOT NULL
       AND p_evidence_ref_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid evidence reference digest'
            USING ERRCODE='22023';
    END IF;

    v_expected_scopes := COALESCE(
        ARRAY(SELECT DISTINCT s FROM unnest(COALESCE(p_expected_scopes,ARRAY[]::text[])) AS s ORDER BY s),
        ARRAY[]::text[]
    );
    v_requested_scopes := COALESCE(
        ARRAY(SELECT DISTINCT s FROM unnest(COALESCE(p_requested_scopes,ARRAY[]::text[])) AS s ORDER BY s),
        ARRAY[]::text[]
    );
    IF cardinality(COALESCE(p_expected_scopes,ARRAY[]::text[])) <> cardinality(v_expected_scopes)
       OR cardinality(COALESCE(p_requested_scopes,ARRAY[]::text[])) <> cardinality(v_requested_scopes)
       OR cardinality(v_expected_scopes) > 128 OR cardinality(v_requested_scopes) > 128
       OR EXISTS (SELECT 1 FROM unnest(v_expected_scopes || v_requested_scopes) AS s
                  WHERE s IS NULL OR s !~ '^[a-z][a-z0-9:_-]{0,127}
        RAISE EXCEPTION 'invalid identity scope set'
            USING ERRCODE='22023';
    END IF;
    IF 'identity:session:revoke' = ANY(v_requested_scopes) THEN
        RAISE EXCEPTION 'tenant membership changes cannot grant global session revocation'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(v_requested_scopes) AS s
         WHERE s LIKE 'identity:membership:%'
    ) AND p_requested_role IS DISTINCT FROM 'tenant_admin' THEN
        RAISE EXCEPTION 'membership administration scopes may only be assigned to tenant administrators'
            USING ERRCODE='42501';
    END IF;

    IF p_action='change_permissions' THEN
        IF p_expected_status <> 'active'
           OR p_requested_role NOT IN ('viewer','analyst','portfolio_manager','risk_officer','tenant_admin') THEN
            RAISE EXCEPTION 'permission changes require an active membership and valid role'
                USING ERRCODE='22023';
        END IF;
    ELSE
        IF p_expected_status <> 'disabled' OR p_requested_role IS NOT NULL
           OR cardinality(v_requested_scopes) <> 0 THEN
            RAISE EXCEPTION 'reactivation requires a disabled membership and preserves existing permissions'
                USING ERRCODE='22023';
        END IF;
    END IF;

    SELECT request_id,decision_sha256 INTO v_request_id,v_existing_hash
      FROM nexora_private.identity_membership_change_requests
     WHERE tenant_id=v_tenant AND idempotency_key=p_idempotency_key;
    IF FOUND THEN
        IF v_existing_hash <> p_decision_sha256 THEN
            RAISE EXCEPTION 'identity membership idempotency key conflicts with a different decision'
                USING ERRCODE='23505';
        END IF;
        RETURN v_request_id;
    END IF;

    SELECT role_code,scopes,status INTO v_current_role,v_current_scopes,v_current_status
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'target tenant membership does not exist'
            USING ERRCODE='23503';
    END IF;
    v_current_scopes := COALESCE(
        ARRAY(SELECT DISTINCT s FROM unnest(COALESCE(v_current_scopes,ARRAY[]::text[])) AS s ORDER BY s),
        ARRAY[]::text[]
    );
    IF v_current_role <> p_expected_role OR v_current_status <> p_expected_status
       OR v_current_scopes IS DISTINCT FROM v_expected_scopes THEN
        RAISE EXCEPTION 'target membership changed since request was prepared'
            USING ERRCODE='40001';
    END IF;

    INSERT INTO nexora_private.identity_membership_change_requests(
        tenant_id,target_subject,action,expected_role,expected_scopes,expected_status,
        requested_role,requested_scopes,reason_code,evidence_ref_sha256,
        initiator_subject,idempotency_key,decision_sha256,expires_at
    ) VALUES (
        v_tenant,p_target_subject,p_action,p_expected_role,v_expected_scopes,p_expected_status,
        p_requested_role,v_requested_scopes,p_reason_code,p_evidence_ref_sha256,
        v_actor,p_idempotency_key,p_decision_sha256,p_expires_at
    )
    ON CONFLICT (tenant_id,idempotency_key) DO NOTHING
    RETURNING request_id INTO v_request_id;

    IF v_request_id IS NULL THEN
        SELECT request_id,decision_sha256 INTO v_request_id,v_existing_hash
          FROM nexora_private.identity_membership_change_requests
         WHERE tenant_id=v_tenant AND idempotency_key=p_idempotency_key;
        IF v_existing_hash <> p_decision_sha256 THEN
            RAISE EXCEPTION 'identity membership idempotency key conflicts with a different decision'
                USING ERRCODE='23505';
        END IF;
        RETURN v_request_id;
    END IF;

    INSERT INTO nexora_private.identity_membership_audit(
        tenant_id,request_id,actor_subject,target_subject,event_type,action,
        reason_code,decision_sha256,evidence_ref_sha256,correlation_id,payload
    ) VALUES (
        v_tenant,v_request_id,v_actor,p_target_subject,'change_requested',p_action,
        p_reason_code,p_decision_sha256,p_evidence_ref_sha256,
        'identity-request:' || v_request_id::text,
        jsonb_build_object('request_id',v_request_id,'action',p_action,
                           'expected_role',p_expected_role,'expected_status',p_expected_status,
                           'requested_role',p_requested_role,'requested_scopes',v_requested_scopes,
                           'expected_scopes',v_expected_scopes,'reason_code',p_reason_code)
    );
    RETURN v_request_id;
END
$function$;
ALTER FUNCTION nexora_private.request_identity_membership_change(
    text,text,text,text[],text,text,text[],text,text,text,text,timestamptz
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.request_identity_membership_change(
    text,text,text,text[],text,text,text[],text,text,text,text,timestamptz
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.request_identity_membership_change(
    text,text,text,text[],text,text,text[],text,text,text,text,timestamptz
) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.get_identity_membership_change_request(
    p_request_id uuid
)
RETURNS TABLE(
    request_id uuid,
    target_subject text,
    action text,
    expected_role text,
    expected_scopes text[],
    expected_status text,
    requested_role text,
    requested_scopes text[],
    reason_code text,
    evidence_ref_sha256 char(64),
    initiator_subject text,
    decision_sha256 char(64),
    expires_at timestamptz,
    status text
)
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT (nexora_private.current_has_scope('identity:membership:approve')
               OR nexora_private.current_has_scope('identity:membership:request')) THEN
        RAISE EXCEPTION 'signed identity membership request or approval context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active';
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT (
           (nexora_private.current_has_scope('identity:membership:approve')
            AND 'identity:membership:approve'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[])))
           OR (nexora_private.current_has_scope('identity:membership:request')
            AND 'identity:membership:request'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[])))
       ) THEN
        RAISE EXCEPTION 'active tenant administrator with current identity scope is required'
            USING ERRCODE='42501';
    END IF;
    RETURN QUERY
    SELECT r.request_id,r.target_subject,r.action,r.expected_role,r.expected_scopes,
           r.expected_status,r.requested_role,r.requested_scopes,r.reason_code,
           r.evidence_ref_sha256,r.initiator_subject,r.decision_sha256,r.expires_at,
           CASE WHEN r.status='pending' AND r.expires_at <= statement_timestamp()
                THEN 'expired' ELSE r.status END
      FROM nexora_private.identity_membership_change_requests AS r
     WHERE r.tenant_id=v_tenant AND r.request_id=p_request_id
       AND (nexora_private.current_has_scope('identity:membership:approve')
            OR r.initiator_subject=v_actor);
END
$function$;
ALTER FUNCTION nexora_private.get_identity_membership_change_request(uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.get_identity_membership_change_request(uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.get_identity_membership_change_request(uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.consume_identity_approval_nonce(
    p_nonce text,
    p_expires_at timestamptz,
    p_decision_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve') THEN
        RAISE EXCEPTION 'signed identity:membership:approve context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active'
     FOR SHARE;
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT ('identity:membership:approve'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))) THEN
        RAISE EXCEPTION 'active tenant administrator with current approval scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_nonce IS NULL OR length(trim(p_nonce)) NOT BETWEEN 1 AND 255
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_expires_at > clock_timestamp() + interval '10 minutes'
       OR p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid identity approval nonce'
            USING ERRCODE='22023';
    END IF;
    INSERT INTO nexora_private.identity_approval_nonces(
        tenant_id,nonce,approver_subject,decision_sha256,expires_at
    ) VALUES (v_tenant,p_nonce,v_actor,p_decision_sha256,p_expires_at)
    ON CONFLICT (tenant_id,nonce) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.consume_identity_approval_nonce(text,timestamptz,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.consume_identity_approval_nonce(text,timestamptz,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.consume_identity_approval_nonce(text,timestamptz,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.apply_identity_membership_change(
    p_request_id uuid,
    p_decision_sha256 text,
    p_nonce text,
    p_approval_evidence_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
    v_request nexora_private.identity_membership_change_requests%ROWTYPE;
    v_current_role text;
    v_current_scopes text[];
    v_current_status text;
    v_privileged boolean;
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve') THEN
        RAISE EXCEPTION 'signed identity:membership:approve context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active'
     FOR SHARE;
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT ('identity:membership:approve'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))) THEN
        RAISE EXCEPTION 'active tenant administrator with current approval scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$'
       OR p_approval_evidence_sha256 IS NULL OR p_approval_evidence_sha256 !~ '^[0-9a-f]{64}$'
       OR p_nonce IS NULL OR length(trim(p_nonce)) NOT BETWEEN 1 AND 255 THEN
        RAISE EXCEPTION 'invalid identity approval evidence'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_request
      FROM nexora_private.identity_membership_change_requests
     WHERE tenant_id=v_tenant AND request_id=p_request_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identity membership change request not found'
            USING ERRCODE='P0002';
    END IF;
    IF v_request.status='applied' THEN
        RETURN false;
    END IF;
    IF v_request.status <> 'pending' OR v_request.expires_at <= clock_timestamp()
       OR v_request.decision_sha256 <> p_decision_sha256 THEN
        RAISE EXCEPTION 'identity membership change request is expired or mismatched'
            USING ERRCODE='40001';
    END IF;
    IF v_actor=v_request.initiator_subject OR v_actor=v_request.target_subject THEN
        RAISE EXCEPTION 'identity membership change requires an independent approver'
            USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM nexora_private.identity_approval_nonces AS nonce
         WHERE nonce.tenant_id=v_tenant AND nonce.nonce=p_nonce
           AND nonce.approver_subject=v_actor
           AND nonce.decision_sha256=v_request.decision_sha256
           AND nonce.expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'identity approval nonce is missing, expired or mismatched'
            USING ERRCODE='42501';
    END IF;

    SELECT role_code,scopes,status INTO v_current_role,v_current_scopes,v_current_status
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_request.target_subject
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'target tenant membership no longer exists'
            USING ERRCODE='40001';
    END IF;
    v_current_scopes := COALESCE(
        ARRAY(SELECT DISTINCT s FROM unnest(COALESCE(v_current_scopes,ARRAY[]::text[])) AS s ORDER BY s),
        ARRAY[]::text[]
    );
    IF v_current_role <> v_request.expected_role
       OR v_current_status <> v_request.expected_status
       OR v_current_scopes IS DISTINCT FROM v_request.expected_scopes THEN
        RAISE EXCEPTION 'target membership changed after the request was created'
            USING ERRCODE='40001';
    END IF;

    v_privileged := v_request.requested_role IN ('tenant_admin','risk_officer')
        OR v_request.expected_role IN ('tenant_admin','risk_officer')
        OR 'identity:membership:approve_privileged' = ANY(v_request.requested_scopes)
        OR 'identity:membership:approve_privileged' = ANY(v_request.expected_scopes);
    PERFORM 1 FROM nexora.tenant_memberships AS initiator
     WHERE initiator.tenant_id=v_tenant
       AND initiator.subject_id=v_request.initiator_subject
       AND initiator.status='active'
       AND initiator.role_code='tenant_admin'
       AND 'identity:membership:request'=ANY(COALESCE(initiator.scopes,ARRAY[]::text[]))
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'membership request initiator is no longer authorized'
            USING ERRCODE='42501';
    END IF;
    IF v_privileged AND NOT (
        nexora_private.current_has_scope('identity:membership:approve_privileged')
        AND 'identity:membership:approve_privileged'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))
    ) THEN
        RAISE EXCEPTION 'privileged membership approval scope is required'
            USING ERRCODE='42501';
    END IF;

    IF v_request.action='change_permissions' THEN
        UPDATE nexora.tenant_memberships
           SET role_code=v_request.requested_role, scopes=v_request.requested_scopes
         WHERE tenant_id=v_tenant AND subject_id=v_request.target_subject;
    ELSIF v_request.action='reactivate' THEN
        UPDATE nexora.tenant_memberships
           SET status='active'
         WHERE tenant_id=v_tenant AND subject_id=v_request.target_subject;
    ELSE
        RAISE EXCEPTION 'unsupported identity membership change action'
            USING ERRCODE='22023';
    END IF;

    UPDATE nexora_private.identity_membership_change_requests
       SET status='applied',approved_by=v_actor,approved_at=clock_timestamp(),
           applied_at=clock_timestamp(),approval_evidence_sha256=p_approval_evidence_sha256
     WHERE tenant_id=v_tenant AND request_id=p_request_id;

    INSERT INTO nexora_private.identity_membership_audit(
        tenant_id,request_id,actor_subject,target_subject,event_type,action,
        reason_code,decision_sha256,evidence_ref_sha256,approval_evidence_sha256,
        correlation_id,payload
    ) VALUES (
        v_tenant,p_request_id,v_actor,v_request.target_subject,'change_applied',
        v_request.action,v_request.reason_code,v_request.decision_sha256,
        v_request.evidence_ref_sha256,p_approval_evidence_sha256,
        'identity-approval:' || p_request_id::text,
        jsonb_build_object('request_id',p_request_id,'action',v_request.action,
                           'requested_role',v_request.requested_role,
                           'requested_scopes',v_request.requested_scopes,
                           'approved_by',v_actor)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.apply_identity_membership_change(uuid,text,text,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.apply_identity_membership_change(uuid,text,text,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.apply_identity_membership_change(uuid,text,text,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.suspend_identity_membership(
    p_target_subject text,
    p_reason_code text,
    p_evidence_ref_sha256 text,
    p_decision_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
    v_target_status text;
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:suspend') THEN
        RAISE EXCEPTION 'signed identity:membership:suspend context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active'
     FOR SHARE;
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT ('identity:membership:suspend'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[])))
       OR v_actor=p_target_subject THEN
        RAISE EXCEPTION 'independent active tenant administrator is required to suspend membership'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR length(trim(p_target_subject)) NOT BETWEEN 1 AND 255
       OR p_target_subject <> trim(p_target_subject)
       OR p_reason_code NOT IN ('offboarding','security_incident','compliance_review','user_request')
       OR (p_evidence_ref_sha256 IS NOT NULL AND p_evidence_ref_sha256 !~ '^[0-9a-f]{64}$')
       OR p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid membership suspension request'
            USING ERRCODE='22023';
    END IF;
    SELECT status INTO v_target_status
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'target tenant membership does not exist'
            USING ERRCODE='23503';
    END IF;
    IF v_target_status='disabled' THEN
        RETURN false;
    END IF;
    UPDATE nexora.tenant_memberships
       SET status='disabled'
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject;
    INSERT INTO nexora_private.identity_membership_audit(
        tenant_id,actor_subject,target_subject,event_type,action,reason_code,
        decision_sha256,evidence_ref_sha256,correlation_id,payload
    ) VALUES (
        v_tenant,v_actor,p_target_subject,'membership_suspended','suspend',
        p_reason_code,p_decision_sha256,p_evidence_ref_sha256,
        'identity-suspend:' || p_decision_sha256,
        jsonb_build_object('target_subject',p_target_subject,'reason_code',p_reason_code)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.suspend_identity_membership(text,text,text,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.suspend_identity_membership(text,text,text,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.suspend_identity_membership(text,text,text,text)
    TO nexora_api_runtime;

COMMENT ON TABLE nexora_private.identity_membership_change_requests IS
    'Tenant-scoped membership changes requiring independent approval; direct runtime DML is denied.';
COMMENT ON TABLE nexora_private.identity_approval_nonces IS
    'One-time tenant-scoped approval nonce consumption, append-only and transaction-bound to membership mutation.';
COMMENT ON TABLE nexora_private.identity_membership_audit IS
    'Append-only tenant-scoped audit evidence for membership requests, approvals and suspensions.';
) THEN
        RAISE EXCEPTION 'invalid identity scope set'
            USING ERRCODE='22023';
    END IF;
    IF 'identity:session:revoke' = ANY(v_requested_scopes) THEN
        RAISE EXCEPTION 'tenant membership changes cannot grant global session revocation'
            USING ERRCODE='42501';
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(v_requested_scopes) AS s
         WHERE s LIKE 'identity:membership:%'
    ) AND p_requested_role IS DISTINCT FROM 'tenant_admin' THEN
        RAISE EXCEPTION 'membership administration scopes may only be assigned to tenant administrators'
            USING ERRCODE='42501';
    END IF;

    IF p_action='change_permissions' THEN
        IF p_expected_status <> 'active'
           OR p_requested_role NOT IN ('viewer','analyst','portfolio_manager','risk_officer','tenant_admin') THEN
            RAISE EXCEPTION 'permission changes require an active membership and valid role'
                USING ERRCODE='22023';
        END IF;
    ELSE
        IF p_expected_status <> 'disabled' OR p_requested_role IS NOT NULL
           OR cardinality(v_requested_scopes) <> 0 THEN
            RAISE EXCEPTION 'reactivation requires a disabled membership and preserves existing permissions'
                USING ERRCODE='22023';
        END IF;
    END IF;

    SELECT role_code,scopes,status INTO v_current_role,v_current_scopes,v_current_status
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'target tenant membership does not exist'
            USING ERRCODE='23503';
    END IF;
    v_current_scopes := COALESCE(
        ARRAY(SELECT DISTINCT s FROM unnest(COALESCE(v_current_scopes,ARRAY[]::text[])) AS s ORDER BY s),
        ARRAY[]::text[]
    );
    IF v_current_role <> p_expected_role OR v_current_status <> p_expected_status
       OR v_current_scopes IS DISTINCT FROM v_expected_scopes THEN
        RAISE EXCEPTION 'target membership changed since request was prepared'
            USING ERRCODE='40001';
    END IF;

    INSERT INTO nexora_private.identity_membership_change_requests(
        tenant_id,target_subject,action,expected_role,expected_scopes,expected_status,
        requested_role,requested_scopes,reason_code,evidence_ref_sha256,
        initiator_subject,idempotency_key,decision_sha256,expires_at
    ) VALUES (
        v_tenant,p_target_subject,p_action,p_expected_role,v_expected_scopes,p_expected_status,
        p_requested_role,v_requested_scopes,p_reason_code,p_evidence_ref_sha256,
        v_actor,p_idempotency_key,p_decision_sha256,p_expires_at
    )
    ON CONFLICT (tenant_id,idempotency_key) DO NOTHING
    RETURNING request_id INTO v_request_id;

    IF v_request_id IS NULL THEN
        SELECT request_id,decision_sha256 INTO v_request_id,v_existing_hash
          FROM nexora_private.identity_membership_change_requests
         WHERE tenant_id=v_tenant AND idempotency_key=p_idempotency_key;
        IF v_existing_hash <> p_decision_sha256 THEN
            RAISE EXCEPTION 'identity membership idempotency key conflicts with a different decision'
                USING ERRCODE='23505';
        END IF;
        RETURN v_request_id;
    END IF;

    INSERT INTO nexora_private.identity_membership_audit(
        tenant_id,request_id,actor_subject,target_subject,event_type,action,
        reason_code,decision_sha256,evidence_ref_sha256,correlation_id,payload
    ) VALUES (
        v_tenant,v_request_id,v_actor,p_target_subject,'change_requested',p_action,
        p_reason_code,p_decision_sha256,p_evidence_ref_sha256,
        'identity-request:' || v_request_id::text,
        jsonb_build_object('request_id',v_request_id,'action',p_action,
                           'expected_role',p_expected_role,'expected_status',p_expected_status,
                           'requested_role',p_requested_role,'requested_scopes',v_requested_scopes,
                           'expected_scopes',v_expected_scopes,'reason_code',p_reason_code)
    );
    RETURN v_request_id;
END
$function$;
ALTER FUNCTION nexora_private.request_identity_membership_change(
    text,text,text,text[],text,text,text[],text,text,text,text,timestamptz
) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.request_identity_membership_change(
    text,text,text,text[],text,text,text[],text,text,text,text,timestamptz
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.request_identity_membership_change(
    text,text,text,text[],text,text,text[],text,text,text,text,timestamptz
) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.get_identity_membership_change_request(
    p_request_id uuid
)
RETURNS TABLE(
    request_id uuid,
    target_subject text,
    action text,
    expected_role text,
    expected_scopes text[],
    expected_status text,
    requested_role text,
    requested_scopes text[],
    reason_code text,
    evidence_ref_sha256 char(64),
    initiator_subject text,
    decision_sha256 char(64),
    expires_at timestamptz,
    status text
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT (nexora_private.current_has_scope('identity:membership:approve')
               OR nexora_private.current_has_scope('identity:membership:request')) THEN
        RAISE EXCEPTION 'signed identity membership request or approval context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active';
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT (
           (nexora_private.current_has_scope('identity:membership:approve')
            AND 'identity:membership:approve'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[])))
           OR (nexora_private.current_has_scope('identity:membership:request')
            AND 'identity:membership:request'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[])))
       ) THEN
        RAISE EXCEPTION 'active tenant administrator with current identity scope is required'
            USING ERRCODE='42501';
    END IF;
    RETURN QUERY
    SELECT r.request_id,r.target_subject,r.action,r.expected_role,r.expected_scopes,
           r.expected_status,r.requested_role,r.requested_scopes,r.reason_code,
           r.evidence_ref_sha256,r.initiator_subject,r.decision_sha256,r.expires_at,
           CASE WHEN r.status='pending' AND r.expires_at <= statement_timestamp()
                THEN 'expired' ELSE r.status END
      FROM nexora_private.identity_membership_change_requests AS r
     WHERE r.tenant_id=v_tenant AND r.request_id=p_request_id
       AND (nexora_private.current_has_scope('identity:membership:approve')
            OR r.initiator_subject=v_actor);
END
$function$;
ALTER FUNCTION nexora_private.get_identity_membership_change_request(uuid)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.get_identity_membership_change_request(uuid)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.get_identity_membership_change_request(uuid)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.consume_identity_approval_nonce(
    p_nonce text,
    p_expires_at timestamptz,
    p_decision_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve') THEN
        RAISE EXCEPTION 'signed identity:membership:approve context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active';
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT ('identity:membership:approve'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))) THEN
        RAISE EXCEPTION 'active tenant administrator with current approval scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_nonce IS NULL OR length(trim(p_nonce)) NOT BETWEEN 1 AND 255
       OR p_expires_at IS NULL OR p_expires_at <= clock_timestamp()
       OR p_expires_at > clock_timestamp() + interval '10 minutes'
       OR p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid identity approval nonce'
            USING ERRCODE='22023';
    END IF;
    INSERT INTO nexora_private.identity_approval_nonces(
        tenant_id,nonce,approver_subject,decision_sha256,expires_at
    ) VALUES (v_tenant,p_nonce,v_actor,p_decision_sha256,p_expires_at)
    ON CONFLICT (tenant_id,nonce) DO NOTHING;
    RETURN FOUND;
END
$function$;
ALTER FUNCTION nexora_private.consume_identity_approval_nonce(text,timestamptz,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.consume_identity_approval_nonce(text,timestamptz,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.consume_identity_approval_nonce(text,timestamptz,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.apply_identity_membership_change(
    p_request_id uuid,
    p_decision_sha256 text,
    p_nonce text,
    p_approval_evidence_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
    v_request nexora_private.identity_membership_change_requests%ROWTYPE;
    v_current_role text;
    v_current_scopes text[];
    v_current_status text;
    v_privileged boolean;
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:approve') THEN
        RAISE EXCEPTION 'signed identity:membership:approve context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active';
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT ('identity:membership:approve'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))) THEN
        RAISE EXCEPTION 'active tenant administrator with current approval scope is required'
            USING ERRCODE='42501';
    END IF;
    IF p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$'
       OR p_approval_evidence_sha256 IS NULL OR p_approval_evidence_sha256 !~ '^[0-9a-f]{64}$'
       OR p_nonce IS NULL OR length(trim(p_nonce)) NOT BETWEEN 1 AND 255 THEN
        RAISE EXCEPTION 'invalid identity approval evidence'
            USING ERRCODE='22023';
    END IF;

    SELECT * INTO v_request
      FROM nexora_private.identity_membership_change_requests
     WHERE tenant_id=v_tenant AND request_id=p_request_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'identity membership change request not found'
            USING ERRCODE='P0002';
    END IF;
    IF v_request.status='applied' THEN
        RETURN false;
    END IF;
    IF v_request.status <> 'pending' OR v_request.expires_at <= clock_timestamp()
       OR v_request.decision_sha256 <> p_decision_sha256 THEN
        RAISE EXCEPTION 'identity membership change request is expired or mismatched'
            USING ERRCODE='40001';
    END IF;
    IF v_actor=v_request.initiator_subject OR v_actor=v_request.target_subject THEN
        RAISE EXCEPTION 'identity membership change requires an independent approver'
            USING ERRCODE='42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM nexora_private.identity_approval_nonces AS nonce
         WHERE nonce.tenant_id=v_tenant AND nonce.nonce=p_nonce
           AND nonce.approver_subject=v_actor
           AND nonce.decision_sha256=v_request.decision_sha256
           AND nonce.expires_at > clock_timestamp()
    ) THEN
        RAISE EXCEPTION 'identity approval nonce is missing, expired or mismatched'
            USING ERRCODE='42501';
    END IF;

    SELECT role_code,scopes,status INTO v_current_role,v_current_scopes,v_current_status
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_request.target_subject
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'target tenant membership no longer exists'
            USING ERRCODE='40001';
    END IF;
    v_current_scopes := COALESCE(
        ARRAY(SELECT DISTINCT s FROM unnest(COALESCE(v_current_scopes,ARRAY[]::text[])) AS s ORDER BY s),
        ARRAY[]::text[]
    );
    IF v_current_role <> v_request.expected_role
       OR v_current_status <> v_request.expected_status
       OR v_current_scopes IS DISTINCT FROM v_request.expected_scopes THEN
        RAISE EXCEPTION 'target membership changed after the request was created'
            USING ERRCODE='40001';
    END IF;

    v_privileged := v_request.requested_role IN ('tenant_admin','risk_officer')
        OR v_request.expected_role IN ('tenant_admin','risk_officer')
        OR 'identity:membership:approve_privileged' = ANY(v_request.requested_scopes)
        OR 'identity:membership:approve_privileged' = ANY(v_request.expected_scopes);
    IF NOT EXISTS (
        SELECT 1 FROM nexora.tenant_memberships AS initiator
         WHERE initiator.tenant_id=v_tenant
           AND initiator.subject_id=v_request.initiator_subject
           AND initiator.status='active'
           AND initiator.role_code='tenant_admin'
           AND 'identity:membership:request'=ANY(COALESCE(initiator.scopes,ARRAY[]::text[]))
    ) THEN
        RAISE EXCEPTION 'membership request initiator is no longer authorized'
            USING ERRCODE='42501';
    END IF;
    IF v_privileged AND NOT (
        nexora_private.current_has_scope('identity:membership:approve_privileged')
        AND 'identity:membership:approve_privileged'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[]))
    ) THEN
        RAISE EXCEPTION 'privileged membership approval scope is required'
            USING ERRCODE='42501';
    END IF;

    IF v_request.action='change_permissions' THEN
        UPDATE nexora.tenant_memberships
           SET role_code=v_request.requested_role, scopes=v_request.requested_scopes
         WHERE tenant_id=v_tenant AND subject_id=v_request.target_subject;
    ELSIF v_request.action='reactivate' THEN
        UPDATE nexora.tenant_memberships
           SET status='active'
         WHERE tenant_id=v_tenant AND subject_id=v_request.target_subject;
    ELSE
        RAISE EXCEPTION 'unsupported identity membership change action'
            USING ERRCODE='22023';
    END IF;

    UPDATE nexora_private.identity_membership_change_requests
       SET status='applied',approved_by=v_actor,approved_at=clock_timestamp(),
           applied_at=clock_timestamp(),approval_evidence_sha256=p_approval_evidence_sha256
     WHERE tenant_id=v_tenant AND request_id=p_request_id;

    INSERT INTO nexora_private.identity_membership_audit(
        tenant_id,request_id,actor_subject,target_subject,event_type,action,
        reason_code,decision_sha256,evidence_ref_sha256,approval_evidence_sha256,
        correlation_id,payload
    ) VALUES (
        v_tenant,p_request_id,v_actor,v_request.target_subject,'change_applied',
        v_request.action,v_request.reason_code,v_request.decision_sha256,
        v_request.evidence_ref_sha256,p_approval_evidence_sha256,
        'identity-approval:' || p_request_id::text,
        jsonb_build_object('request_id',p_request_id,'action',v_request.action,
                           'requested_role',v_request.requested_role,
                           'requested_scopes',v_request.requested_scopes,
                           'approved_by',v_actor)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.apply_identity_membership_change(uuid,text,text,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.apply_identity_membership_change(uuid,text,text,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.apply_identity_membership_change(uuid,text,text,text)
    TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.suspend_identity_membership(
    p_target_subject text,
    p_reason_code text,
    p_evidence_ref_sha256 text,
    p_decision_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant uuid;
    v_actor text;
    v_actor_role text;
    v_actor_scopes text[];
    v_target_status text;
BEGIN
    v_tenant := NULLIF(nexora_private.current_tenant_id(), '')::uuid;
    v_actor := nexora_private.current_subject_id();
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:membership:suspend') THEN
        RAISE EXCEPTION 'signed identity:membership:suspend context is required'
            USING ERRCODE='42501';
    END IF;
    SELECT role_code,scopes INTO v_actor_role,v_actor_scopes FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=v_actor AND status='active';
    IF NOT FOUND OR v_actor_role IS DISTINCT FROM 'tenant_admin'
       OR NOT ('identity:membership:suspend'=ANY(COALESCE(v_actor_scopes,ARRAY[]::text[])))
       OR v_actor=p_target_subject THEN
        RAISE EXCEPTION 'independent active tenant administrator is required to suspend membership'
            USING ERRCODE='42501';
    END IF;
    IF p_target_subject IS NULL OR length(trim(p_target_subject)) NOT BETWEEN 1 AND 255
       OR p_target_subject <> trim(p_target_subject)
       OR p_reason_code NOT IN ('offboarding','security_incident','compliance_review','user_request')
       OR (p_evidence_ref_sha256 IS NOT NULL AND p_evidence_ref_sha256 !~ '^[0-9a-f]{64}$')
       OR p_decision_sha256 IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid membership suspension request'
            USING ERRCODE='22023';
    END IF;
    SELECT status INTO v_target_status
      FROM nexora.tenant_memberships
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'target tenant membership does not exist'
            USING ERRCODE='23503';
    END IF;
    IF v_target_status='disabled' THEN
        RETURN false;
    END IF;
    UPDATE nexora.tenant_memberships
       SET status='disabled'
     WHERE tenant_id=v_tenant AND subject_id=p_target_subject;
    INSERT INTO nexora_private.identity_membership_audit(
        tenant_id,actor_subject,target_subject,event_type,action,reason_code,
        decision_sha256,evidence_ref_sha256,correlation_id,payload
    ) VALUES (
        v_tenant,v_actor,p_target_subject,'membership_suspended','suspend',
        p_reason_code,p_decision_sha256,p_evidence_ref_sha256,
        'identity-suspend:' || p_decision_sha256,
        jsonb_build_object('target_subject',p_target_subject,'reason_code',p_reason_code)
    );
    RETURN true;
END
$function$;
ALTER FUNCTION nexora_private.suspend_identity_membership(text,text,text,text)
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.suspend_identity_membership(text,text,text,text)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.suspend_identity_membership(text,text,text,text)
    TO nexora_api_runtime;

COMMENT ON TABLE nexora_private.identity_membership_change_requests IS
    'Tenant-scoped membership changes requiring independent approval; direct runtime DML is denied.';
COMMENT ON TABLE nexora_private.identity_approval_nonces IS
    'One-time tenant-scoped approval nonce consumption, append-only and transaction-bound to membership mutation.';
COMMENT ON TABLE nexora_private.identity_membership_audit IS
    'Append-only tenant-scoped audit evidence for membership requests, approvals and suspensions.';
