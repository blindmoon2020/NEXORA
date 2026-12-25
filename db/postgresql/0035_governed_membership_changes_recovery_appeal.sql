-- NEXORA migration 0035: governed role changes, invitation cancellation,
-- recovery and appeal. All writes are transaction-bound SECURITY DEFINER calls.
-- Runtime never receives direct table DML. Privilege increases are dual-control.
ALTER TABLE nexora_private.membership_lifecycle_audit
    DROP CONSTRAINT IF EXISTS membership_lifecycle_audit_event_type_check;
ALTER TABLE nexora_private.membership_lifecycle_audit
    ADD CONSTRAINT membership_lifecycle_audit_event_type_check CHECK (event_type IN (
        'invitation_created','invitation_approved','invitation_consumed',
        'invitation_revoked','invitation_expired','membership_suspended',
        'membership_offboarded','membership_role_change_requested',
        'membership_role_changed','invitation_cancelled',
        'membership_recovery_requested','membership_appeal_submitted',
        'membership_reinstated','membership_recovery_denied',
        'membership_appeal_decided','administrator_reconstitution_requested'
    ));

CREATE TABLE IF NOT EXISTS nexora_private.membership_governance_requests (
    request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    target_subject text NOT NULL,
    action_code text NOT NULL CHECK (action_code IN (
        'role_change','recovery','appeal','administrator_reconstitution'
    )),
    requested_role text,
    requested_policy_version integer,
    expected_membership_version bigint NOT NULL CHECK (expected_membership_version > 0),
    initiator_subject text NOT NULL,
    approver_subject text,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','approved','applied','denied','expired')),
    decision_sha256 char(64) NOT NULL CHECK (decision_sha256 ~ '^[0-9a-f]{64}$'),
    reason_code text NOT NULL CHECK (reason_code IN (
        'business_need','user_request','security_incident','compliance'
    )),
    correlation_id uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    decided_at timestamptz,
    CHECK (approver_subject IS NULL OR approver_subject <> initiator_subject),
    CHECK ((action_code='role_change') = (requested_role IS NOT NULL)),
    CHECK ((action_code='role_change') = (requested_policy_version IS NOT NULL)),
    FOREIGN KEY (requested_role,requested_policy_version)
        REFERENCES nexora_private.tenant_role_policies(role_code,policy_version)
);
ALTER TABLE nexora_private.membership_governance_requests OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_governance_requests
    FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_governance_pending
    ON nexora_private.membership_governance_requests(tenant_id,target_subject,expires_at)
    WHERE status='pending';

CREATE TABLE IF NOT EXISTS nexora_private.membership_recovery_cases (
    case_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    subject_id text NOT NULL,
    case_type text NOT NULL CHECK (case_type IN ('recovery','appeal')),
    requested_by text NOT NULL,
    reason_code text NOT NULL CHECK (reason_code IN (
        'user_request','security_incident','compliance'
    )),
    evidence_sha256 char(64) NOT NULL CHECK (evidence_sha256 ~ '^[0-9a-f]{64}$'),
    correlation_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','approved','denied','closed')),
    reviewer_subject text,
    review_reason text,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reviewed_at timestamptz,
    expires_at timestamptz NOT NULL,
    CHECK (reviewer_subject IS NULL OR reviewer_subject <> requested_by)
);
ALTER TABLE nexora_private.membership_recovery_cases OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.membership_recovery_cases
    FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
CREATE INDEX IF NOT EXISTS ix_membership_recovery_pending
    ON nexora_private.membership_recovery_cases(tenant_id,subject_id,created_at DESC)
    WHERE status='pending';

CREATE OR REPLACE FUNCTION nexora_private.cancel_membership_invitation(
    p_invitation_id uuid,p_reason_code text,p_correlation_id uuid
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_invitation nexora_private.membership_invitations%ROWTYPE;
    v_nonce uuid; v_key_id text;
BEGIN
    IF v_tenant IS NULL OR v_actor IS NULL
       OR NOT nexora_private.current_has_scope('identity:invitation:create')
       OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
       OR p_reason_code NOT IN ('user_request','security_incident','compliance')
       OR p_correlation_id IS NULL THEN
        RAISE EXCEPTION 'authorized MFA invitation cancellation required' USING ERRCODE='42501';
    END IF;
    SELECT * INTO v_invitation FROM nexora_private.membership_invitations
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id FOR UPDATE;
    IF NOT FOUND OR v_invitation.status<>'pending'
       OR v_invitation.expires_at<=clock_timestamp()
       OR (v_invitation.created_by<>v_actor AND NOT EXISTS (
          SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
           AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
           AND 'identity:invitation:create'=ANY(m.scopes)
       )) THEN
        RAISE EXCEPTION 'invitation cannot be cancelled' USING ERRCODE='42501';
    END IF;
    UPDATE nexora_private.membership_invitations SET status='revoked'
     WHERE tenant_id=v_tenant AND invitation_id=p_invitation_id AND status='pending';
    IF NOT FOUND THEN RETURN false; END IF;
    SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
     WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
    IF v_nonce IS NULL OR v_key_id IS NULL THEN
       RAISE EXCEPTION 'signed tenant context evidence unavailable' USING ERRCODE='42501';
    END IF;
    PERFORM nexora_private.write_membership_lifecycle_audit(
      v_tenant,v_actor,v_invitation.target_subject,'invitation_cancelled',
      p_reason_code,p_correlation_id,NULL,
      jsonb_build_object('invitation_id',p_invitation_id,
        'token_sha256',v_invitation.token_sha256,'context_nonce',v_nonce,'context_key_id',v_key_id));
    RETURN true;
END $function$;
ALTER FUNCTION nexora_private.cancel_membership_invitation(uuid,text,uuid) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.cancel_membership_invitation(uuid,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.cancel_membership_invitation(uuid,text,uuid) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.request_membership_role_change(
 p_target_subject text,p_expected_version bigint,p_role_code text,
 p_reason_code text,p_correlation_id uuid,p_decision_sha256 text
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_target nexora.tenant_memberships%ROWTYPE;
    v_policy nexora_private.tenant_role_policies%ROWTYPE;
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL
    OR NOT nexora_private.current_has_scope('identity:membership:approve')
    OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
    OR p_target_subject=v_actor OR p_expected_version<=0
    OR p_reason_code NOT IN ('business_need','user_request','security_incident','compliance')
    OR p_correlation_id IS NULL OR p_decision_sha256 !~ '^[0-9a-f]{64}$' THEN
   RAISE EXCEPTION 'authorized MFA role change request required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=p_target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active' OR v_target.version<>p_expected_version THEN
   RAISE EXCEPTION 'membership missing, inactive or stale' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=p_role_code AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'no active role policy' USING ERRCODE='22023'; END IF;
 IF p_role_code=v_target.role_code THEN
   RAISE EXCEPTION 'requested role is already assigned' USING ERRCODE='22023';
 END IF;
 INSERT INTO nexora_private.membership_governance_requests(
  tenant_id,target_subject,action_code,requested_role,requested_policy_version,
  expected_membership_version,initiator_subject,decision_sha256,reason_code,
  correlation_id,expires_at)
 VALUES(v_tenant,p_target_subject,'role_change',p_role_code,v_policy.policy_version,
  p_expected_version,v_actor,p_decision_sha256,p_reason_code,p_correlation_id,
  clock_timestamp()+interval '15 minutes') RETURNING request_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,p_target_subject,'membership_role_change_requested',
  p_reason_code,p_correlation_id,p_expected_version,
  jsonb_build_object('request_id',v_id,'from_role',v_target.role_code,
    'to_role',p_role_code,'policy_version',v_policy.policy_version,
    'decision_sha256',p_decision_sha256));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.request_membership_role_change(text,bigint,text,text,uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.request_membership_role_change(text,bigint,text,text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.request_membership_role_change(text,bigint,text,text,uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.approve_membership_governance_request(
 p_request_id uuid,p_decision_sha256 text
) RETURNS bigint LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_req nexora_private.membership_governance_requests%ROWTYPE;
    v_target nexora.tenant_memberships%ROWTYPE;
    v_policy nexora_private.tenant_role_policies%ROWTYPE;
    v_nonce uuid; v_key_id text; v_new_version bigint;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_decision_sha256 IS NULL
    OR p_decision_sha256 !~ '^[0-9a-f]{64}
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR NOT nexora_private.current_has_scope('identity:membership:recovery:submit')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;

    OR NOT nexora_private.current_has_scope('identity:membership:approve')
    OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa') THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;
 THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR NOT nexora_private.current_has_scope('identity:membership:recovery:submit')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;

    OR NOT nexora_private.current_has_scope('identity:membership:approve')
    OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa') THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;
 THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR NOT nexora_private.current_has_scope('identity:membership:recovery:submit')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;

    OR NOT nexora_private.current_has_scope('identity:membership:approve')
    OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa') THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;
 THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR NOT nexora_private.current_has_scope('identity:membership:recovery:submit')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;

    OR NOT nexora_private.current_has_scope('identity:membership:approve')
    OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa') THEN
   RAISE EXCEPTION 'independent MFA approval required' USING ERRCODE='42501';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m WHERE m.tenant_id=v_tenant
   AND m.subject_id=v_actor AND m.status='active' AND m.role_code='tenant_admin'
   AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'active tenant administrator required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_req FROM nexora_private.membership_governance_requests
  WHERE tenant_id=v_tenant AND request_id=p_request_id FOR UPDATE;
 IF NOT FOUND OR v_req.status<>'pending' OR v_req.expires_at<=clock_timestamp()
   OR v_req.initiator_subject=v_actor OR v_req.decision_sha256<>p_decision_sha256 THEN
   RAISE EXCEPTION 'request expired, replayed, mismatched or self-approved' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_target FROM nexora.tenant_memberships
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject FOR UPDATE;
 IF NOT FOUND OR v_target.status<>'active'
   OR v_target.version<>v_req.expected_membership_version THEN
   RAISE EXCEPTION 'membership changed since request' USING ERRCODE='40001';
 END IF;
 SELECT * INTO v_policy FROM nexora_private.tenant_role_policies
  WHERE role_code=v_req.requested_role AND policy_version=v_req.requested_policy_version
    AND active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'requested policy version is no longer active' USING ERRCODE='40001'; END IF;
 UPDATE nexora.tenant_memberships SET role_code=v_req.requested_role,
   scopes=v_policy.scopes,version=version+1,updated_at=clock_timestamp()
  WHERE tenant_id=v_tenant AND subject_id=v_req.target_subject
  RETURNING version INTO v_new_version;
 UPDATE nexora_private.membership_governance_requests SET status='applied',
   approver_subject=v_actor,decided_at=clock_timestamp()
  WHERE request_id=p_request_id AND tenant_id=v_tenant AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'approval was already consumed' USING ERRCODE='40001'; END IF;
 SELECT nonce,key_id INTO v_nonce,v_key_id FROM nexora_private.tenant_contexts
  WHERE backend_pid=pg_backend_pid() AND transaction_id=pg_current_xact_id();
 IF v_nonce IS NULL OR v_key_id IS NULL THEN RAISE EXCEPTION 'signed context unavailable' USING ERRCODE='42501'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_req.target_subject,'membership_role_changed',
  v_req.reason_code,v_req.correlation_id,v_new_version,
  jsonb_build_object('request_id',p_request_id,'initiator',v_req.initiator_subject,
   'approver',v_actor,'decision_sha256',v_req.decision_sha256,
   'role_code',v_req.requested_role,'policy_version',v_req.requested_policy_version,
   'membership_version',v_new_version,'context_nonce',v_nonce,'context_key_id',v_key_id));
 RETURN v_new_version;
END $function$;
ALTER FUNCTION nexora_private.approve_membership_governance_request(uuid,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.approve_membership_governance_request(uuid,text) TO nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.submit_membership_recovery_case(
 p_case_type text,p_reason_code text,p_evidence_sha256 text,
 p_correlation_id uuid,p_expires_at timestamptz
) RETURNS uuid LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_id uuid;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_case_type NOT IN ('recovery','appeal')
   OR p_reason_code NOT IN ('user_request','security_incident','compliance')
   OR p_evidence_sha256 !~ '^[0-9a-f]{64}$' OR p_correlation_id IS NULL
   OR p_expires_at<=clock_timestamp()
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
        AND m.status IN ('active','suspended')) THEN
   RAISE EXCEPTION 'valid tenant membership recovery or appeal case required' USING ERRCODE='42501';
 END IF;
 INSERT INTO nexora_private.membership_recovery_cases(
  tenant_id,subject_id,case_type,requested_by,reason_code,evidence_sha256,
  correlation_id,expires_at)
 VALUES(v_tenant,v_actor,p_case_type,v_actor,p_reason_code,p_evidence_sha256,
  p_correlation_id,p_expires_at) RETURNING case_id INTO v_id;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_actor,
  CASE WHEN p_case_type='appeal' THEN 'membership_appeal_submitted'
       ELSE 'membership_recovery_requested' END,
  p_reason_code,p_correlation_id,NULL,
  jsonb_build_object('case_id',v_id,'evidence_sha256',p_evidence_sha256,'expires_at',p_expires_at));
 RETURN v_id;
END $function$;
ALTER FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.submit_membership_recovery_case(text,text,text,uuid,timestamptz) TO nexora_api_runtime;

-- Human reviewer decision is recorded separately. Reinstatement is intentionally
-- not performed by this function: it requires the dual-control governance request
-- path and must fail closed if two eligible administrators do not exist.
CREATE OR REPLACE FUNCTION nexora_private.review_membership_recovery_case(
 p_case_id uuid,p_approve boolean,p_review_reason text
) RETURNS boolean LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,nexora_private,nexora AS $function$
DECLARE v_tenant uuid:=nexora_private.current_tenant_id()::uuid;
    v_actor text:=nexora_private.current_subject_id();
    v_case nexora_private.membership_recovery_cases%ROWTYPE;
BEGIN
 IF v_tenant IS NULL OR v_actor IS NULL OR p_approve IS NULL
   OR p_review_reason IS NULL OR length(trim(p_review_reason)) NOT BETWEEN 1 AND 500
   OR NOT nexora_private.current_has_scope('identity:membership:approve')
   OR NOT nexora_private.current_has_scope('identity:membership:manage:mfa')
   OR NOT EXISTS(SELECT 1 FROM nexora.tenant_memberships m
      WHERE m.tenant_id=v_tenant AND m.subject_id=v_actor
       AND m.status='active' AND m.role_code='tenant_admin'
       AND 'identity:membership:approve'=ANY(m.scopes)) THEN
   RAISE EXCEPTION 'independent MFA human reviewer required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO v_case FROM nexora_private.membership_recovery_cases
  WHERE tenant_id=v_tenant AND case_id=p_case_id FOR UPDATE;
 IF NOT FOUND OR v_case.status<>'pending' OR v_case.expires_at<=clock_timestamp()
   OR v_case.requested_by=v_actor THEN
   RAISE EXCEPTION 'case expired, replayed or reviewer is not independent' USING ERRCODE='42501';
 END IF;
 UPDATE nexora_private.membership_recovery_cases SET
  status=CASE WHEN p_approve THEN 'approved' ELSE 'denied' END,
  reviewer_subject=v_actor,review_reason=trim(p_review_reason),reviewed_at=clock_timestamp()
 WHERE tenant_id=v_tenant AND case_id=p_case_id AND status='pending';
 IF NOT FOUND THEN RAISE EXCEPTION 'case decision already consumed' USING ERRCODE='40001'; END IF;
 PERFORM nexora_private.write_membership_lifecycle_audit(
  v_tenant,v_actor,v_case.subject_id,
  CASE WHEN p_approve THEN 'membership_appeal_decided' ELSE 'membership_recovery_denied' END,
  v_case.reason_code,v_case.correlation_id,NULL,
  jsonb_build_object('case_id',p_case_id,'case_type',v_case.case_type,
   'requester',v_case.requested_by,'reviewer',v_actor,'approved',p_approve,
   'review_reason',trim(p_review_reason)));
 RETURN p_approve;
END $function$;
ALTER FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora_private.review_membership_recovery_case(uuid,boolean,text) TO nexora_api_runtime;
