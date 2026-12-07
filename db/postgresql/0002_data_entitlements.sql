-- NEXORA migration 0002: tenant-scoped data licensing entitlements.
-- Apply after 0001_core.sql. Runtime roles receive grants separately via deployment/IaC.

CREATE TABLE IF NOT EXISTS nexora.data_entitlements (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    entitlement_id uuid NOT NULL DEFAULT gen_random_uuid(),
    provider_id text NOT NULL,
    instrument_scope text[] NOT NULL,
    purpose_scope text[] NOT NULL,
    allow_storage boolean NOT NULL DEFAULT false,
    allow_display boolean NOT NULL DEFAULT false,
    allow_redistribution boolean NOT NULL DEFAULT false,
    allow_external_ai boolean NOT NULL DEFAULT false,
    territory_code char(2) NOT NULL,
    valid_from timestamptz NOT NULL,
    valid_until timestamptz NOT NULL,
    retention_until timestamptz,
    agreement_hash char(64) NOT NULL,
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended', 'expired', 'revoked')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, entitlement_id),
    CHECK (length(trim(provider_id)) > 0),
    CHECK (cardinality(instrument_scope) > 0),
    CHECK (cardinality(purpose_scope) > 0),
    CHECK (purpose_scope <@ ARRAY['research', 'portfolio_analysis', 'display', 'redistribution', 'external_ai']::text[]),
    CHECK (valid_until > valid_from),
    CHECK (retention_until IS NULL OR (retention_until > valid_from AND retention_until <= valid_until)),
    CHECK (territory_code ~ '^[A-Z]{2}$'),
    CHECK (agreement_hash ~ '^[0-9a-f]{64}$'),
    CHECK (NOT allow_display OR 'display' = ANY(purpose_scope)),
    CHECK (NOT allow_redistribution OR 'redistribution' = ANY(purpose_scope)),
    CHECK (NOT allow_external_ai OR 'external_ai' = ANY(purpose_scope))
);

CREATE INDEX IF NOT EXISTS ix_entitlements_provider_status
    ON nexora.data_entitlements(tenant_id, provider_id, status, valid_until);
CREATE INDEX IF NOT EXISTS ix_entitlements_instrument_scope
    ON nexora.data_entitlements USING GIN(instrument_scope);
CREATE INDEX IF NOT EXISTS ix_entitlements_purpose_scope
    ON nexora.data_entitlements USING GIN(purpose_scope);

ALTER TABLE nexora.data_entitlements ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.data_entitlements FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON nexora.data_entitlements;
CREATE POLICY tenant_isolation ON nexora.data_entitlements
    USING (
        tenant_id = NULLIF(current_setting('nexora.tenant_id', true), '')::uuid
    )
    WITH CHECK (
        tenant_id = NULLIF(current_setting('nexora.tenant_id', true), '')::uuid
    );
