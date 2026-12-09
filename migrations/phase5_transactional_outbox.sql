CREATE SCHEMA IF NOT EXISTS nexora;

CREATE TABLE IF NOT EXISTS nexora.transactional_outbox (
    tenant_id text NOT NULL,
    event_id text NOT NULL,
    topic text NOT NULL,
    payload jsonb NOT NULL,
    payload_sha256 char(64) NOT NULL,
    occurred_at timestamptz NOT NULL,
    available_at timestamptz NOT NULL DEFAULT now(),
    state text NOT NULL CHECK (state IN ('pending','leased','delivered','dead')),
    worker_id text,
    lease_token uuid,
    lease_until timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    delivered_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id,event_id),
    CHECK ((state='leased') = (worker_id IS NOT NULL AND lease_token IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK ((state='delivered') = (delivered_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS transactional_outbox_claim_idx
    ON nexora.transactional_outbox (tenant_id,available_at,occurred_at,event_id)
    WHERE state IN ('pending','leased');

CREATE TABLE IF NOT EXISTS nexora.outbox_audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id text NOT NULL,
    event_id text NOT NULL,
    action text NOT NULL CHECK (action IN ('renewed','delivered','pending','dead')),
    worker_id text NOT NULL,
    lease_token uuid NOT NULL,
    payload_sha256 char(64) NOT NULL,
    previous_hash char(64) NOT NULL,
    entry_hash char(64) NOT NULL,
    recorded_at timestamptz NOT NULL,
    FOREIGN KEY (tenant_id,event_id)
      REFERENCES nexora.transactional_outbox(tenant_id,event_id)
);
CREATE INDEX IF NOT EXISTS outbox_audit_event_idx
    ON nexora.outbox_audit (tenant_id,event_id,audit_id);

CREATE OR REPLACE FUNCTION nexora.reject_outbox_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'outbox audit is append-only';
END;
$$;
DROP TRIGGER IF EXISTS outbox_audit_no_update ON nexora.outbox_audit;
CREATE TRIGGER outbox_audit_no_update BEFORE UPDATE OR DELETE
ON nexora.outbox_audit FOR EACH ROW
EXECUTE FUNCTION nexora.reject_outbox_audit_mutation();

ALTER TABLE nexora.transactional_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.transactional_outbox FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS outbox_tenant_isolation ON nexora.transactional_outbox;
CREATE POLICY outbox_tenant_isolation ON nexora.transactional_outbox
USING (tenant_id = current_setting('nexora.tenant_id', true))
WITH CHECK (tenant_id = current_setting('nexora.tenant_id', true));

ALTER TABLE nexora.outbox_audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.outbox_audit FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS outbox_audit_tenant_isolation ON nexora.outbox_audit;
CREATE POLICY outbox_audit_tenant_isolation ON nexora.outbox_audit
USING (tenant_id = current_setting('nexora.tenant_id', true))
WITH CHECK (tenant_id = current_setting('nexora.tenant_id', true));
