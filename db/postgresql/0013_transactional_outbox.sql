-- NEXORA migration 0010: tenant-scoped transactional outbox and paper-fill event integration.
-- Applied after 0009_paper_accounting.sql by the checksum-verified migration runner.

CREATE TABLE IF NOT EXISTS nexora.transactional_outbox (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    event_id text NOT NULL,
    topic text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 char(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    occurred_at timestamptz NOT NULL,
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    state text NOT NULL CHECK (state IN ('pending','leased','delivered','dead')),
    worker_id text,
    lease_token uuid,
    lease_until timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    delivered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,event_id),
    CHECK ((state='leased') = (worker_id IS NOT NULL AND lease_token IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK ((state='delivered') = (delivered_at IS NOT NULL)),
    CHECK (length(trim(event_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(topic)) BETWEEN 1 AND 200)
);
CREATE INDEX IF NOT EXISTS ix_transactional_outbox_claim
    ON nexora.transactional_outbox (tenant_id,available_at,occurred_at,event_id)
    WHERE state IN ('pending','leased');

CREATE TABLE IF NOT EXISTS nexora.outbox_audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL,
    event_id text NOT NULL,
    action text NOT NULL CHECK (action IN ('renewed','delivered','pending','dead')),
    worker_id text NOT NULL,
    lease_token uuid NOT NULL,
    payload_sha256 char(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    previous_hash char(64) NOT NULL CHECK (previous_hash ~ '^[0-9a-f]{64}$'),
    entry_hash char(64) NOT NULL CHECK (entry_hash ~ '^[0-9a-f]{64}$'),
    recorded_at timestamptz NOT NULL,
    FOREIGN KEY (tenant_id,event_id)
      REFERENCES nexora.transactional_outbox(tenant_id,event_id)
);
CREATE INDEX IF NOT EXISTS ix_outbox_audit_event
    ON nexora.outbox_audit (tenant_id,event_id,audit_id);

CREATE OR REPLACE FUNCTION nexora.reject_outbox_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'outbox audit is append-only';
END;
$$;
DROP TRIGGER IF EXISTS outbox_audit_no_update_delete ON nexora.outbox_audit;
CREATE TRIGGER outbox_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora.outbox_audit
FOR EACH ROW EXECUTE FUNCTION nexora.reject_outbox_audit_mutation();

ALTER TABLE nexora.transactional_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.transactional_outbox FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS outbox_tenant_isolation ON nexora.transactional_outbox;
CREATE POLICY outbox_tenant_isolation ON nexora.transactional_outbox
USING (tenant_id = NULLIF(current_setting('nexora.tenant_id', true),'')::uuid)
WITH CHECK (tenant_id = NULLIF(current_setting('nexora.tenant_id', true),'')::uuid);

ALTER TABLE nexora.outbox_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.outbox_audit FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS outbox_audit_tenant_isolation ON nexora.outbox_audit;
CREATE POLICY outbox_audit_tenant_isolation ON nexora.outbox_audit
USING (tenant_id = NULLIF(current_setting('nexora.tenant_id', true),'')::uuid)
WITH CHECK (tenant_id = NULLIF(current_setting('nexora.tenant_id', true),'')::uuid);

-- The trigger runs in the same PostgreSQL transaction as the fill/accounting function.
-- Therefore a failed accounting write cannot leave an orphaned outbox event, and a
-- failed outbox insert rolls back the fill, account, position and audit changes.
CREATE OR REPLACE FUNCTION nexora.enqueue_paper_fill_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nexora
AS $enqueue$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF NULLIF(current_setting('nexora.tenant_id', true),'') IS NULL
       OR NULLIF(current_setting('nexora.tenant_id', true),'')::uuid <> NEW.tenant_id THEN
        RAISE EXCEPTION 'trusted tenant context is required for paper-fill outbox';
    END IF;

    v_payload := jsonb_build_object(
        'event_type','paper.fill.recorded',
        'tenant_id',NEW.tenant_id,
        'fill_id',NEW.fill_id,
        'order_id',NEW.order_id,
        'execution_price',NEW.execution_price,
        'executed_quantity',NEW.executed_quantity,
        'fee_amount',NEW.fee_amount,
        'fee_currency',NEW.fee_currency,
        'executed_at',NEW.executed_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');

    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.fill_id::text,'paper.fill.recorded',
        v_payload,v_payload_hash,NEW.executed_at,'pending'
    )
    ON CONFLICT (tenant_id,event_id) DO NOTHING;

    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.fill_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-fill outbox event identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$enqueue$;

GRANT USAGE ON SCHEMA nexora TO nexora_paper_execution_owner;
GRANT SELECT,INSERT ON nexora.transactional_outbox TO nexora_paper_execution_owner;
ALTER FUNCTION nexora.enqueue_paper_fill_outbox() OWNER TO nexora_paper_execution_owner;

DROP TRIGGER IF EXISTS paper_fills_enqueue_outbox ON nexora.paper_fills;
CREATE TRIGGER paper_fills_enqueue_outbox
AFTER INSERT ON nexora.paper_fills
FOR EACH ROW EXECUTE FUNCTION nexora.enqueue_paper_fill_outbox();

-- The application worker receives only tenant-scoped table privileges from deployment/IaC.
