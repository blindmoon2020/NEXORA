-- NEXORA migration 0022: database-enforced outbox transitions and audit append.
-- Runtime roles cannot forge audit rows or release quarantine without the
-- validated transition triggers. The audit chain is serialized per tenant.

ALTER TABLE nexora.outbox_audit
    ADD COLUMN IF NOT EXISTS actor_principal text NOT NULL DEFAULT 'legacy-unattributed';
ALTER TABLE nexora.outbox_audit
    ADD COLUMN IF NOT EXISTS hash_version smallint NOT NULL DEFAULT 1
        CHECK (hash_version IN (1,2));

ALTER TABLE nexora.outbox_audit
    DROP CONSTRAINT IF EXISTS outbox_audit_action_check;
ALTER TABLE nexora.outbox_audit
    ADD CONSTRAINT outbox_audit_action_check
    CHECK (action IN ('claimed','renewed','delivered','pending','dead','released'));

CREATE UNIQUE INDEX IF NOT EXISTS uq_outbox_quarantine_open_event
    ON nexora.outbox_quarantine(tenant_id,event_id)
    WHERE released_at IS NULL;

-- Only the dedicated non-login security owner may write the audit chain or
-- perform the outbox state change caused by an evidenced quarantine release.
GRANT USAGE ON SCHEMA nexora TO nexora_security_owner;
GRANT SELECT ON nexora.transactional_outbox,nexora.outbox_quarantine
    TO nexora_security_owner;
GRANT SELECT,INSERT ON nexora.outbox_audit TO nexora_security_owner;
GRANT USAGE,SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq TO nexora_security_owner;
REVOKE USAGE ON SEQUENCE nexora.outbox_audit_audit_id_seq
    FROM nexora_runtime,nexora_operations_runtime;
GRANT SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq
    TO nexora_runtime,nexora_operations_runtime;
GRANT UPDATE (state,available_at,worker_id,lease_token,lease_until,attempts,
              delivered_at,updated_at)
    ON nexora.transactional_outbox TO nexora_security_owner;
GRANT USAGE ON SCHEMA nexora_private TO nexora_security_owner;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_security_owner;

REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON nexora.outbox_audit
    FROM nexora_runtime,nexora_operations_runtime;
GRANT SELECT ON nexora.outbox_audit TO nexora_runtime,nexora_operations_runtime;
REVOKE UPDATE ON nexora.transactional_outbox FROM nexora_operations_runtime;

CREATE OR REPLACE FUNCTION nexora.guard_transactional_outbox_transition()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant text;
BEGIN
    v_tenant := nexora_private.current_tenant_id();
    IF v_tenant IS NULL OR v_tenant <> NEW.tenant_id::text THEN
        RAISE EXCEPTION 'authenticated tenant context is required for outbox mutation'
            USING ERRCODE='42501';
    END IF;

    IF (to_jsonb(OLD) - ARRAY[
            'state','available_at','worker_id','lease_token','lease_until',
            'attempts','delivered_at','updated_at'
        ]) IS DISTINCT FROM
       (to_jsonb(NEW) - ARRAY[
            'state','available_at','worker_id','lease_token','lease_until',
            'attempts','delivered_at','updated_at'
        ]) THEN
        RAISE EXCEPTION 'outbox event identity and payload fields are immutable'
            USING ERRCODE='42501';
    END IF;

    IF OLD.state='pending' AND NEW.state='leased' THEN
        IF NEW.worker_id IS NULL OR NEW.lease_token IS NULL OR NEW.lease_until IS NULL
           OR NEW.attempts <> OLD.attempts + 1
           OR NEW.delivered_at IS NOT NULL THEN
            RAISE EXCEPTION 'invalid pending-to-leased claim transition'
                USING ERRCODE='23514';
        END IF;
    ELSIF OLD.state='leased' AND NEW.state='leased' THEN
        IF NEW.worker_id IS NULL OR NEW.lease_token IS NULL OR NEW.lease_until IS NULL
           OR NEW.delivered_at IS NOT NULL THEN
            RAISE EXCEPTION 'invalid leased-to-leased transition'
                USING ERRCODE='23514';
        END IF;
        IF NEW.lease_token=OLD.lease_token THEN
            IF NEW.worker_id IS DISTINCT FROM OLD.worker_id
               OR NEW.attempts <> OLD.attempts
               OR NEW.lease_until <= OLD.lease_until THEN
                RAISE EXCEPTION 'invalid lease renewal transition'
                    USING ERRCODE='23514';
            END IF;
        ELSE
            IF NEW.attempts <> OLD.attempts + 1
               OR OLD.lease_until > NEW.updated_at THEN
                RAISE EXCEPTION 'lease reclaim requires an expired prior lease'
                    USING ERRCODE='23514';
            END IF;
        END IF;
    ELSIF OLD.state='leased' AND NEW.state='delivered' THEN
        IF OLD.lease_until <= NEW.updated_at
           OR NEW.delivered_at IS NULL
           OR NEW.worker_id IS NOT NULL OR NEW.lease_token IS NOT NULL
           OR NEW.lease_until IS NOT NULL OR NEW.attempts <> OLD.attempts THEN
            RAISE EXCEPTION 'invalid or expired lease acknowledgement'
                USING ERRCODE='23514';
        END IF;
    ELSIF OLD.state='leased' AND NEW.state IN ('pending','dead') THEN
        IF OLD.lease_until <= NEW.updated_at
           OR NEW.worker_id IS NOT NULL OR NEW.lease_token IS NOT NULL
           OR NEW.lease_until IS NOT NULL OR NEW.delivered_at IS NOT NULL
           OR NEW.attempts <> OLD.attempts THEN
            RAISE EXCEPTION 'invalid or expired lease rejection'
                USING ERRCODE='23514';
        END IF;
    ELSIF OLD.state='dead' AND NEW.state='pending' THEN
        IF NEW.attempts <> 0 OR NEW.worker_id IS NOT NULL
           OR NEW.lease_token IS NOT NULL OR NEW.lease_until IS NOT NULL
           OR NEW.delivered_at IS NOT NULL
           OR NOT EXISTS (
               SELECT 1 FROM nexora.outbox_quarantine AS q
                WHERE q.tenant_id=OLD.tenant_id
                  AND q.event_id=OLD.event_id
                  AND q.released_at IS NOT NULL
                  AND q.release_evidence_sha256 IS NOT NULL
           ) THEN
            RAISE EXCEPTION 'dead event can be requeued only by an evidenced quarantine release'
                USING ERRCODE='23514';
        END IF;
    ELSE
        RAISE EXCEPTION 'unsupported outbox state transition: % -> %',OLD.state,NEW.state
            USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION nexora.guard_transactional_outbox_transition() FROM PUBLIC;

DROP TRIGGER IF EXISTS transactional_outbox_guard_transition ON nexora.transactional_outbox;
CREATE TRIGGER transactional_outbox_guard_transition
BEFORE UPDATE ON nexora.transactional_outbox
FOR EACH ROW EXECUTE FUNCTION nexora.guard_transactional_outbox_transition();

CREATE OR REPLACE FUNCTION nexora.append_outbox_audit_transition()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora,nexora_private,public
AS $function$
DECLARE
    v_action text;
    v_worker_id text;
    v_lease_token uuid;
    v_evidence_sha256 text;
    v_previous_hash text;
    v_entry_hash text;
    v_material text := '';
    v_part text;
    v_recorded_at timestamptz;
    v_actor_principal text := session_user;
BEGIN
    IF OLD.state='pending' AND NEW.state='leased' THEN
        v_action := 'claimed';
        v_worker_id := NEW.worker_id;
        v_lease_token := NEW.lease_token;
    ELSIF OLD.state='leased' AND NEW.state='leased' THEN
        IF NEW.lease_token=OLD.lease_token THEN
            v_action := 'renewed';
        ELSE
            v_action := 'claimed';
        END IF;
        v_worker_id := NEW.worker_id;
        v_lease_token := NEW.lease_token;
    ELSIF OLD.state='leased' AND NEW.state='delivered' THEN
        v_action := 'delivered';
        v_worker_id := OLD.worker_id;
        v_lease_token := OLD.lease_token;
    ELSIF OLD.state='leased' AND NEW.state='pending' THEN
        v_action := 'pending';
        v_worker_id := OLD.worker_id;
        v_lease_token := OLD.lease_token;
    ELSIF OLD.state='leased' AND NEW.state='dead' THEN
        v_action := 'dead';
        v_worker_id := OLD.worker_id;
        v_lease_token := OLD.lease_token;
    ELSIF OLD.state='dead' AND NEW.state='pending' THEN
        v_action := 'released';
        SELECT q.released_by,q.release_evidence_sha256
          INTO v_worker_id,v_evidence_sha256
          FROM nexora.outbox_quarantine AS q
         WHERE q.tenant_id=NEW.tenant_id AND q.event_id=NEW.event_id
           AND q.released_at IS NOT NULL
         ORDER BY q.quarantine_id DESC LIMIT 1;
        v_lease_token := gen_random_uuid();
        v_evidence_sha256 := btrim(v_evidence_sha256);
        IF v_worker_id IS NULL OR v_evidence_sha256 IS NULL THEN
            RAISE EXCEPTION 'release audit requires an evidenced quarantine attestation'
                USING ERRCODE='23514';
        END IF;
    ELSE
        RAISE EXCEPTION 'no audit action maps to outbox transition % -> %',OLD.state,NEW.state
            USING ERRCODE='23514';
    END IF;

    IF nexora_private.current_tenant_id() IS DISTINCT FROM NEW.tenant_id::text THEN
        RAISE EXCEPTION 'audit append requires authenticated tenant context'
            USING ERRCODE='42501';
    END IF;

    v_recorded_at := COALESCE(NEW.updated_at,clock_timestamp());
    PERFORM pg_advisory_xact_lock(hashtext(NEW.tenant_id::text));
    SELECT entry_hash INTO v_previous_hash
      FROM nexora.outbox_audit
     WHERE tenant_id=NEW.tenant_id
     ORDER BY audit_id DESC LIMIT 1;
    v_previous_hash := COALESCE(btrim(v_previous_hash),'0000000000000000000000000000000000000000000000000000000000000000');

    FOREACH v_part IN ARRAY ARRAY[
        NEW.tenant_id::text,
        NEW.event_id,
        v_action,
        v_worker_id,
        v_lease_token::text,
        btrim(NEW.payload_sha256),
        COALESCE(v_evidence_sha256,''),
        v_actor_principal,
        to_char(v_recorded_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        v_previous_hash
    ] LOOP
        v_material := v_material ||
            octet_length(convert_to(v_part,'UTF8'))::text || ':' || v_part;
    END LOOP;

    v_entry_hash := encode(public.digest(convert_to(v_material,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.outbox_audit(
        tenant_id,event_id,action,worker_id,lease_token,payload_sha256,
        evidence_sha256,previous_hash,entry_hash,recorded_at,actor_principal,hash_version
    ) VALUES (
        NEW.tenant_id,NEW.event_id,v_action,v_worker_id,v_lease_token,
        NEW.payload_sha256,v_evidence_sha256,v_previous_hash,v_entry_hash,
        v_recorded_at,v_actor_principal,2
    );
    RETURN NEW;
END
$function$;
ALTER FUNCTION nexora.append_outbox_audit_transition() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora.append_outbox_audit_transition() FROM PUBLIC;

DROP TRIGGER IF EXISTS transactional_outbox_append_audit ON nexora.transactional_outbox;
CREATE TRIGGER transactional_outbox_append_audit
AFTER UPDATE ON nexora.transactional_outbox
FOR EACH ROW EXECUTE FUNCTION nexora.append_outbox_audit_transition();

CREATE OR REPLACE FUNCTION nexora.guard_outbox_quarantine_insert()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_state text;
    v_attempts integer;
    v_payload_sha256 text;
BEGIN
    IF nexora_private.current_tenant_id() IS DISTINCT FROM NEW.tenant_id::text THEN
        RAISE EXCEPTION 'quarantine insert requires authenticated tenant context'
            USING ERRCODE='42501';
    END IF;
    SELECT state,attempts,payload_sha256
      INTO v_state,v_attempts,v_payload_sha256
      FROM nexora.transactional_outbox
     WHERE tenant_id=NEW.tenant_id AND event_id=NEW.event_id
     FOR UPDATE;
    IF v_state IS DISTINCT FROM 'dead'
       OR v_attempts IS DISTINCT FROM NEW.attempts
       OR btrim(v_payload_sha256) IS DISTINCT FROM btrim(NEW.payload_sha256) THEN
        RAISE EXCEPTION 'quarantine record must match a terminal dead outbox event'
            USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION nexora.guard_outbox_quarantine_insert() FROM PUBLIC;
DROP TRIGGER IF EXISTS outbox_quarantine_validate_insert ON nexora.outbox_quarantine;
CREATE TRIGGER outbox_quarantine_validate_insert
BEFORE INSERT ON nexora.outbox_quarantine
FOR EACH ROW EXECUTE FUNCTION nexora.guard_outbox_quarantine_insert();

CREATE OR REPLACE FUNCTION nexora.guard_outbox_quarantine_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $function$
BEGIN
    IF TG_OP='DELETE' THEN
        RAISE EXCEPTION 'outbox quarantine records cannot be deleted';
    END IF;
    IF OLD.quarantine_id IS DISTINCT FROM NEW.quarantine_id
       OR OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
       OR OLD.event_id IS DISTINCT FROM NEW.event_id
       OR OLD.reason_code IS DISTINCT FROM NEW.reason_code
       OR OLD.attempts IS DISTINCT FROM NEW.attempts
       OR OLD.payload_sha256 IS DISTINCT FROM NEW.payload_sha256
       OR OLD.quarantined_at IS DISTINCT FROM NEW.quarantined_at
       OR OLD.released_at IS NOT NULL
       OR NEW.released_at IS NULL
       OR NEW.released_by IS NULL
       OR NEW.release_evidence_sha256 IS NULL
       OR NEW.released_by IS DISTINCT FROM nexora_private.current_subject_id()
       OR NOT nexora_private.current_has_scope('outbox:quarantine:release') THEN
        RAISE EXCEPTION 'quarantine metadata is immutable; only the authenticated subject may attest one release'
            USING ERRCODE='42501';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION nexora.guard_outbox_quarantine_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS outbox_quarantine_immutable ON nexora.outbox_quarantine;
CREATE TRIGGER outbox_quarantine_immutable
BEFORE UPDATE OR DELETE ON nexora.outbox_quarantine
FOR EACH ROW EXECUTE FUNCTION nexora.guard_outbox_quarantine_mutation();

CREATE OR REPLACE FUNCTION nexora.release_quarantined_outbox_after_attestation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog,nexora,nexora_private
AS $function$
BEGIN
    IF OLD.released_at IS NULL AND NEW.released_at IS NOT NULL THEN
        UPDATE nexora.transactional_outbox
           SET state='pending',available_at=clock_timestamp(),attempts=0,
               worker_id=NULL,lease_token=NULL,lease_until=NULL,
               updated_at=clock_timestamp()
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.event_id AND state='dead';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'quarantined event is not in the dead state'
                USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END
$function$;
ALTER FUNCTION nexora.release_quarantined_outbox_after_attestation() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora.release_quarantined_outbox_after_attestation() FROM PUBLIC;

DROP TRIGGER IF EXISTS outbox_quarantine_release_outbox ON nexora.outbox_quarantine;
CREATE TRIGGER outbox_quarantine_release_outbox
AFTER UPDATE OF released_at ON nexora.outbox_quarantine
FOR EACH ROW EXECUTE FUNCTION nexora.release_quarantined_outbox_after_attestation();

-- The security owner is the only principal allowed to update lifecycle fields
-- as a consequence of an authenticated quarantine release.
