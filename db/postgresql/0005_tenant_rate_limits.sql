-- NEXORA migration 0005: tenant-scoped atomic API rate-limit counters.
-- Fixed-window counters are updated atomically by PostgresAtomicWindowStore.
CREATE TABLE IF NOT EXISTS nexora.tenant_rate_limits (
    tenant_id text PRIMARY KEY,
    window_started_at timestamptz NOT NULL,
    request_count integer NOT NULL CHECK (request_count >= 1),
    last_seen_at timestamptz NOT NULL,
    CONSTRAINT tenant_rate_limits_tenant_id_length
        CHECK (length(tenant_id) BETWEEN 1 AND 128)
);

ALTER TABLE nexora.tenant_rate_limits ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.tenant_rate_limits FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_rate_limits_isolation ON nexora.tenant_rate_limits;
CREATE POLICY tenant_rate_limits_isolation
    ON nexora.tenant_rate_limits
    USING (tenant_id = current_setting('nexora.tenant_id', true))
    WITH CHECK (tenant_id = current_setting('nexora.tenant_id', true));

GRANT SELECT, INSERT, UPDATE, DELETE ON nexora.tenant_rate_limits TO nexora_runtime_test;
