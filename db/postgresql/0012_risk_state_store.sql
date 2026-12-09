-- NEXORA migration 0012: atomic tenant-scoped risk snapshots and append-only audit.
-- Existing risk_snapshots remain the immutable version history; heads serialize writers.
CREATE TABLE IF NOT EXISTS nexora.risk_state_heads (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    account_key text NOT NULL,
    current_version bigint NOT NULL DEFAULT 0 CHECK (current_version >= 0),
    as_of_ts bigint,
    state_hash char(64) NOT NULL DEFAULT repeat('0',64)
        CHECK (state_hash ~ '^[0-9a-f]{64}$'),
    audit_head_hash char(64) NOT NULL DEFAULT repeat('0',64)
        CHECK (audit_head_hash ~ '^[0-9a-f]{64}$'),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, account_key),
    CHECK (length(trim(account_key)) BETWEEN 1 AND 200),
    CHECK (
        (current_version = 0 AND as_of_ts IS NULL
            AND state_hash = repeat('0',64) AND audit_head_hash = repeat('0',64))
        OR
        (current_version > 0 AND as_of_ts IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS nexora.risk_state_audit (
    tenant_id uuid NOT NULL,
    account_key text NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    actor_subject text NOT NULL,
    event text NOT NULL,
    state_hash char(64) NOT NULL CHECK (state_hash ~ '^[0-9a-f]{64}$'),
    source_digest_sha256 char(64)
        CHECK (source_digest_sha256 IS NULL OR source_digest_sha256 ~ '^[0-9a-f]{64}$'),
    previous_event_hash char(64) NOT NULL CHECK (previous_event_hash ~ '^[0-9a-f]{64}$'),
    event_hash char(64) NOT NULL CHECK (event_hash ~ '^[0-9a-f]{64}$'),
    payload jsonb NOT NULL,
    payload_canonical text NOT NULL CHECK (payload_canonical::jsonb = payload),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, account_key, version),
    FOREIGN KEY (tenant_id, account_key, version)
        REFERENCES nexora.risk_snapshots(tenant_id, account_key, version),
    CHECK (length(trim(actor_subject)) BETWEEN 1 AND 200),
    CHECK (length(trim(event)) BETWEEN 1 AND 200)
);
CREATE INDEX IF NOT EXISTS ix_risk_state_audit_account_time
    ON nexora.risk_state_audit(tenant_id, account_key, created_at DESC);

CREATE OR REPLACE FUNCTION nexora.guard_risk_state_snapshot_immutable()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, nexora AS $$
BEGIN
    RAISE EXCEPTION 'NEXORA risk-state snapshots are immutable';
END;
$$;

DROP TRIGGER IF EXISTS risk_state_snapshot_immutable ON nexora.risk_snapshots;
CREATE TRIGGER risk_state_snapshot_immutable
BEFORE UPDATE OR DELETE ON nexora.risk_snapshots
FOR EACH ROW EXECUTE FUNCTION nexora.guard_risk_state_snapshot_immutable();

DROP TRIGGER IF EXISTS risk_state_audit_immutable ON nexora.risk_state_audit;
CREATE TRIGGER risk_state_audit_immutable
BEFORE UPDATE OR DELETE ON nexora.risk_state_audit
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

CREATE OR REPLACE FUNCTION nexora.guard_risk_state_head_transition()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, nexora AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'NEXORA risk-state head cannot be deleted';
    ELSIF TG_OP = 'INSERT' THEN
        IF NEW.current_version <> 0 OR NEW.as_of_ts IS NOT NULL
           OR NEW.state_hash <> repeat('0',64)
           OR NEW.audit_head_hash <> repeat('0',64) THEN
            RAISE EXCEPTION 'risk-state head must start at version zero';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.tenant_id <> OLD.tenant_id OR NEW.account_key <> OLD.account_key
       OR NEW.current_version <> OLD.current_version + 1
       OR NEW.as_of_ts IS NULL OR (OLD.as_of_ts IS NOT NULL AND NEW.as_of_ts < OLD.as_of_ts)
       OR NOT EXISTS (
           SELECT 1 FROM nexora.risk_snapshots s
            WHERE s.tenant_id=NEW.tenant_id AND s.account_key=NEW.account_key
              AND s.version=NEW.current_version AND s.state_hash=NEW.state_hash
              AND (s.state->>'as_of_ts')::bigint=NEW.as_of_ts
       )
       OR NOT EXISTS (
           SELECT 1 FROM nexora.risk_state_audit a
            WHERE a.tenant_id=NEW.tenant_id AND a.account_key=NEW.account_key
              AND a.version=NEW.current_version AND a.state_hash=NEW.state_hash
              AND a.event_hash=NEW.audit_head_hash
       ) THEN
        RAISE EXCEPTION 'risk-state head must advance exactly one audited monotonic snapshot';
    END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS risk_state_head_transition_guard ON nexora.risk_state_heads;
CREATE TRIGGER risk_state_head_transition_guard
BEFORE INSERT OR UPDATE OR DELETE ON nexora.risk_state_heads
FOR EACH ROW EXECUTE FUNCTION nexora.guard_risk_state_head_transition();

DO $rls$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['risk_state_heads','risk_state_audit'] LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            t
        );
    END LOOP;
END;
$rls$;

-- Runtime table grants are provisioned explicitly by deployment/IaC.
-- Never grant BYPASSRLS. No live broker or execution permissions are introduced.


CREATE OR REPLACE FUNCTION nexora.guard_risk_state_audit_insert()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, nexora AS $$
DECLARE
    v_head_version bigint;
    v_head_hash char(64);
    v_snapshot jsonb;
    v_snapshot_hash char(64);
BEGIN
    SELECT current_version,audit_head_hash
      INTO v_head_version,v_head_hash
      FROM nexora.risk_state_heads
     WHERE tenant_id=NEW.tenant_id AND account_key=NEW.account_key
     FOR UPDATE;
    IF NOT FOUND OR NEW.version <> v_head_version + 1
       OR NEW.previous_event_hash <> v_head_hash THEN
        RAISE EXCEPTION 'risk-state audit must extend the locked account hash chain by one version';
    END IF;
    SELECT state,state_hash INTO v_snapshot,v_snapshot_hash
      FROM nexora.risk_snapshots
     WHERE tenant_id=NEW.tenant_id AND account_key=NEW.account_key
       AND version=NEW.version;
    IF NOT FOUND OR v_snapshot <> NEW.payload OR v_snapshot_hash <> NEW.state_hash THEN
        RAISE EXCEPTION 'risk-state audit payload must exactly match its immutable snapshot';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS risk_state_audit_insert_guard ON nexora.risk_state_audit;
CREATE TRIGGER risk_state_audit_insert_guard
BEFORE INSERT ON nexora.risk_state_audit
FOR EACH ROW EXECUTE FUNCTION nexora.guard_risk_state_audit_insert();
