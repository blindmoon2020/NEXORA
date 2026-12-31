-- NEXORA migration 0014: durable paper-order lifecycle, outbox inbox and reconciliation evidence.

CREATE TABLE IF NOT EXISTS nexora.paper_order_lifecycle_events (
    tenant_id uuid NOT NULL,
    lifecycle_event_id uuid NOT NULL,
    order_id uuid NOT NULL,
    event_type text NOT NULL CHECK (event_type IN ('cancelled','rejected')),
    idempotency_key text NOT NULL,
    actor_subject text NOT NULL,
    reason text NOT NULL,
    payload_sha256 char(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,lifecycle_event_id),
    UNIQUE (tenant_id,idempotency_key),
    FOREIGN KEY (tenant_id,order_id)
      REFERENCES nexora.paper_orders(tenant_id,order_id),
    CHECK (length(trim(idempotency_key)) BETWEEN 8 AND 200),
    CHECK (length(trim(actor_subject)) BETWEEN 1 AND 200),
    CHECK (length(trim(reason)) BETWEEN 1 AND 1000)
);
CREATE INDEX IF NOT EXISTS ix_paper_order_lifecycle_order
    ON nexora.paper_order_lifecycle_events(tenant_id,order_id,occurred_at);

CREATE TABLE IF NOT EXISTS nexora.paper_reconciliation_runs (
    tenant_id uuid NOT NULL,
    run_id uuid NOT NULL,
    portfolio_id uuid NOT NULL,
    base_currency char(3) NOT NULL,
    cutoff_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('matched','break')),
    input_sha256 char(64) NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
    expected_cash_base numeric(28,10) NOT NULL,
    observed_cash_base numeric(28,10) NOT NULL,
    cash_delta_base numeric(28,10) NOT NULL,
    expected_realized_pnl_base numeric(28,10) NOT NULL,
    observed_realized_pnl_base numeric(28,10) NOT NULL,
    expected_fees_paid_base numeric(28,10) NOT NULL,
    observed_fees_paid_base numeric(28,10) NOT NULL,
    expected_positions jsonb NOT NULL,
    observed_positions jsonb NOT NULL,
    break_codes jsonb NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,run_id),
    FOREIGN KEY (tenant_id,portfolio_id)
      REFERENCES nexora.paper_accounting_accounts(tenant_id,portfolio_id),
    CHECK (base_currency = upper(trim(base_currency))),
    CHECK (created_by = trim(created_by) AND length(created_by) BETWEEN 1 AND 200),
    CHECK (jsonb_typeof(expected_positions) = 'object'),
    CHECK (jsonb_typeof(observed_positions) = 'object'),
    CHECK (jsonb_typeof(break_codes) = 'array')
);
CREATE INDEX IF NOT EXISTS ix_paper_reconciliation_portfolio_time
    ON nexora.paper_reconciliation_runs(tenant_id,portfolio_id,created_at DESC);

CREATE TABLE IF NOT EXISTS nexora.outbox_inbox (
    tenant_id uuid NOT NULL,
    consumer_name text NOT NULL,
    event_id text NOT NULL,
    payload_sha256 char(64) NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    result jsonb NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,consumer_name,event_id),
    FOREIGN KEY (tenant_id,event_id)
      REFERENCES nexora.transactional_outbox(tenant_id,event_id),
    CHECK (length(trim(consumer_name)) BETWEEN 1 AND 120)
);
CREATE INDEX IF NOT EXISTS ix_outbox_inbox_processed
    ON nexora.outbox_inbox(tenant_id,processed_at DESC);

DO $rls$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'paper_order_lifecycle_events',
        'paper_reconciliation_runs',
        'outbox_inbox'
    ] LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY',t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I',t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'',true),'''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'',true),'''')::uuid)',
            t
        );
    END LOOP;
END;
$rls$;

DROP TRIGGER IF EXISTS paper_order_lifecycle_immutable ON nexora.paper_order_lifecycle_events;
CREATE TRIGGER paper_order_lifecycle_immutable
BEFORE UPDATE OR DELETE ON nexora.paper_order_lifecycle_events
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS paper_reconciliation_immutable ON nexora.paper_reconciliation_runs;
CREATE TRIGGER paper_reconciliation_immutable
BEFORE UPDATE OR DELETE ON nexora.paper_reconciliation_runs
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS outbox_inbox_immutable ON nexora.outbox_inbox;
CREATE TRIGGER outbox_inbox_immutable
BEFORE UPDATE OR DELETE ON nexora.outbox_inbox
FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();


CREATE OR REPLACE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, nexora
AS $lifecycle_outbox$
DECLARE
    v_payload jsonb;
    v_payload_hash text;
    v_existing_hash text;
BEGIN
    IF NULLIF(current_setting('nexora.tenant_id',true),'') IS NULL
       OR NULLIF(current_setting('nexora.tenant_id',true),'')::uuid <> NEW.tenant_id THEN
        RAISE EXCEPTION 'trusted tenant context is required for paper-order lifecycle outbox';
    END IF;
    IF nexora_private.current_subject_id() IS DISTINCT FROM NEW.actor_subject THEN
        RAISE EXCEPTION 'paper-order lifecycle actor must match signed tenant subject'
            USING ERRCODE='42501';
    END IF;
    v_payload := jsonb_build_object(
        'event_type','paper.order.' || NEW.event_type,
        'tenant_id',NEW.tenant_id,
        'lifecycle_event_id',NEW.lifecycle_event_id,
        'order_id',NEW.order_id,
        'actor_subject',NEW.actor_subject,
        'reason',NEW.reason,
        'occurred_at',NEW.occurred_at
    );
    v_payload_hash := encode(public.digest(convert_to(v_payload::text,'UTF8'),'sha256'),'hex');
    INSERT INTO nexora.transactional_outbox(
        tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state
    ) VALUES (
        NEW.tenant_id,NEW.lifecycle_event_id::text,
        'paper.order.' || NEW.event_type,v_payload,v_payload_hash,NEW.occurred_at,'pending'
    )
    ON CONFLICT (tenant_id,event_id) DO NOTHING;
    IF NOT FOUND THEN
        SELECT payload_sha256 INTO v_existing_hash
          FROM nexora.transactional_outbox
         WHERE tenant_id=NEW.tenant_id AND event_id=NEW.lifecycle_event_id::text;
        IF v_existing_hash IS DISTINCT FROM v_payload_hash THEN
            RAISE EXCEPTION 'paper-order lifecycle outbox identity conflicts with existing payload';
        END IF;
    END IF;
    RETURN NEW;
END;
$lifecycle_outbox$;

ALTER FUNCTION nexora.enqueue_paper_order_lifecycle_outbox()
    OWNER TO nexora_paper_execution_owner;
REVOKE ALL ON FUNCTION nexora.enqueue_paper_order_lifecycle_outbox() FROM PUBLIC;

DROP TRIGGER IF EXISTS paper_order_lifecycle_enqueue_outbox
    ON nexora.paper_order_lifecycle_events;
CREATE TRIGGER paper_order_lifecycle_enqueue_outbox
AFTER INSERT ON nexora.paper_order_lifecycle_events
FOR EACH ROW EXECUTE FUNCTION nexora.enqueue_paper_order_lifecycle_outbox();

-- Runtime grants are provisioned by deployment/IaC. The authenticated application role
-- needs SELECT/INSERT on the three new tables; no BYPASSRLS role is permitted.
