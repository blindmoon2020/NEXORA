-- Stage 5: validate and serialize outbox audit appends inside a constrained database owner.
-- Runtime roles may read audit evidence and invoke this routine, but cannot INSERT
-- directly into the audit table or allocate its identity sequence.
DO $role$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_audit_owner') THEN
        CREATE ROLE nexora_audit_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
END
$role$;
ALTER ROLE nexora_audit_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;

ALTER TABLE nexora.outbox_audit
    ADD COLUMN IF NOT EXISTS entry_material jsonb;

GRANT USAGE,CREATE ON SCHEMA nexora TO nexora_audit_owner;
GRANT EXECUTE ON FUNCTION nexora.digest(bytea,text) TO nexora_audit_owner;
GRANT SELECT ON nexora.transactional_outbox,nexora.outbox_quarantine,
    nexora.outbox_audit TO nexora_audit_owner;
GRANT UPDATE (state) ON nexora.transactional_outbox TO nexora_audit_owner;
GRANT INSERT ON nexora.outbox_audit TO nexora_audit_owner;
GRANT USAGE,SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq TO nexora_audit_owner;

CREATE OR REPLACE FUNCTION nexora.append_outbox_audit(
    p_tenant_id uuid,
    p_event_id text,
    p_action text,
    p_worker_id text,
    p_lease_token uuid,
    p_payload_sha256 char(64),
    p_recorded_at timestamptz,
    p_evidence_sha256 char(64) DEFAULT NULL
) RETURNS char(64)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nexora
AS $append$
DECLARE
    v_context uuid;
    v_event nexora.transactional_outbox%ROWTYPE;
    v_previous_hash char(64);
    v_material jsonb;
    v_entry_hash char(64);
BEGIN
    v_context := NULLIF(current_setting('nexora.tenant_id',true),'')::uuid;
    IF v_context IS NULL OR v_context IS DISTINCT FROM p_tenant_id THEN
        RAISE EXCEPTION 'authenticated tenant context is required for audit append';
    END IF;
    IF p_event_id IS NULL OR length(trim(p_event_id)) NOT BETWEEN 1 AND 200
       OR p_action NOT IN ('renewed','delivered','pending','dead','released')
       OR p_worker_id IS NULL OR length(trim(p_worker_id)) NOT BETWEEN 1 AND 200
       OR p_lease_token IS NULL OR p_recorded_at IS NULL
       OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR (p_action='released' AND p_evidence_sha256 !~ '^[0-9a-f]{64}$')
       OR (p_action<>'released' AND p_evidence_sha256 IS NOT NULL) THEN
        RAISE EXCEPTION 'invalid outbox audit append parameters';
    END IF;

    -- The event row and chain head are locked in a consistent tenant-scoped order.
    PERFORM pg_advisory_xact_lock(hashtext(p_tenant_id::text));
    SELECT * INTO v_event
      FROM nexora.transactional_outbox
     WHERE tenant_id=p_tenant_id AND event_id=p_event_id
     FOR UPDATE;
    IF NOT FOUND OR v_event.payload_sha256 IS DISTINCT FROM p_payload_sha256 THEN
        RAISE EXCEPTION 'outbox audit event or payload digest does not match';
    END IF;

    IF p_action='renewed' THEN
        IF v_event.state<>'leased' OR v_event.worker_id IS DISTINCT FROM p_worker_id
           OR v_event.lease_token IS DISTINCT FROM p_lease_token
           OR v_event.lease_until IS NULL OR v_event.lease_until<=p_recorded_at THEN
            RAISE EXCEPTION 'renewal audit does not match a live worker lease';
        END IF;
    ELSIF p_action='delivered' THEN
        IF v_event.state<>'delivered' OR v_event.delivered_at IS DISTINCT FROM p_recorded_at THEN
            RAISE EXCEPTION 'delivery audit does not match the durable outbox state';
        END IF;
    ELSIF p_action='pending' THEN
        IF v_event.state<>'pending' OR v_event.attempts<1 THEN
            RAISE EXCEPTION 'retry audit does not match a previously attempted pending outbox event';
        END IF;
    ELSIF p_action='dead' THEN
        IF v_event.state<>'dead' OR v_event.attempts<1 THEN
            RAISE EXCEPTION 'dead-letter audit does not match terminal outbox state';
        END IF;
    ELSIF p_action='released' THEN
        IF v_event.state<>'pending' OR NOT EXISTS (
            SELECT 1 FROM nexora.outbox_quarantine q
             WHERE q.tenant_id=p_tenant_id AND q.event_id=p_event_id
               AND q.released_at IS NOT NULL AND q.released_by=p_worker_id
               AND q.release_evidence_sha256=p_evidence_sha256
        ) THEN
            RAISE EXCEPTION 'release audit does not match an evidenced quarantine release';
        END IF;
    END IF;

    IF p_action IN ('delivered','released') AND EXISTS (
        SELECT 1 FROM nexora.outbox_audit a
         WHERE a.tenant_id=p_tenant_id AND a.event_id=p_event_id
           AND a.action=p_action
    ) THEN
        RAISE EXCEPTION 'outbox terminal audit action already recorded';
    END IF;

    SELECT entry_hash INTO v_previous_hash
      FROM nexora.outbox_audit
     WHERE tenant_id=p_tenant_id
     ORDER BY audit_id DESC
     LIMIT 1;
    v_previous_hash := COALESCE(v_previous_hash,repeat('0',64));

    v_material := jsonb_build_object(
        'tenant_id',p_tenant_id::text,
        'event_id',p_event_id,
        'action',p_action,
        'worker_id',p_worker_id,
        'lease_token',p_lease_token::text,
        'payload_sha256',p_payload_sha256,
        'evidence_sha256',p_evidence_sha256,
        'recorded_at',p_recorded_at,
        'previous_hash',v_previous_hash
    );
    v_entry_hash := encode(nexora.digest(convert_to(v_material::text,'UTF8'),'sha256'),'hex');

    INSERT INTO nexora.outbox_audit(
        tenant_id,event_id,action,worker_id,lease_token,payload_sha256,
        evidence_sha256,previous_hash,entry_hash,recorded_at,entry_material
    ) VALUES (
        p_tenant_id,p_event_id,p_action,p_worker_id,p_lease_token,p_payload_sha256,
        p_evidence_sha256,v_previous_hash,v_entry_hash,p_recorded_at,v_material
    );
    RETURN v_entry_hash;
END;
$append$;

ALTER FUNCTION nexora.append_outbox_audit(uuid,text,text,text,uuid,character,timestamptz,character)
    OWNER TO nexora_audit_owner;
REVOKE ALL PRIVILEGES ON FUNCTION
    nexora.append_outbox_audit(uuid,text,text,text,uuid,character,timestamptz,character)
    FROM PUBLIC;

REVOKE CREATE ON SCHEMA nexora FROM nexora_audit_owner;
