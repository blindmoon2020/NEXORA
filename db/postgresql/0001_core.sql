-- NEXORA PostgreSQL foundation migration 0001
-- Target: PostgreSQL 15+. Apply only in an isolated migration environment first.
-- Tenant context MUST be set by trusted server code with SET LOCAL after authentication.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE SCHEMA IF NOT EXISTS nexora;

CREATE TABLE IF NOT EXISTS nexora.tenants (
    tenant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_key text NOT NULL UNIQUE,
    display_name text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','closed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (length(trim(tenant_key)) BETWEEN 2 AND 100),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 200)
);

CREATE TABLE IF NOT EXISTS nexora.tenant_memberships (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    subject_id text NOT NULL,
    role_code text NOT NULL CHECK (role_code IN ('viewer','analyst','portfolio_manager','risk_officer','tenant_admin')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, subject_id)
);
CREATE INDEX IF NOT EXISTS ix_memberships_subject_status
    ON nexora.tenant_memberships(subject_id, status);

CREATE TABLE IF NOT EXISTS nexora.instruments (
    instrument_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_symbol text NOT NULL UNIQUE,
    asset_class text NOT NULL,
    quote_currency char(3) NOT NULL,
    active boolean NOT NULL DEFAULT true,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (canonical_symbol = upper(trim(canonical_symbol))),
    CHECK (asset_class IN ('equity','etf','fx','fixed_income','commodity','crypto','fund','index','other'))
);

CREATE TABLE IF NOT EXISTS nexora.market_observations (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    observed_at timestamptz NOT NULL,
    observation_id uuid NOT NULL DEFAULT gen_random_uuid(),
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    interval_code text NOT NULL,
    source_id text NOT NULL,
    fetched_at timestamptz NOT NULL,
    open numeric(28,10) NOT NULL,
    high numeric(28,10) NOT NULL,
    low numeric(28,10) NOT NULL,
    close numeric(28,10) NOT NULL,
    volume numeric(32,10) NOT NULL DEFAULT 0,
    quality_status text NOT NULL DEFAULT 'unverified'
      CHECK (quality_status IN ('unverified','accepted','rejected','quarantined')),
    provenance jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (tenant_id, observed_at, observation_id),
    UNIQUE (tenant_id, instrument_id, interval_code, observed_at, source_id),
    CHECK (fetched_at >= observed_at - interval '365 days'),
    CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0 AND volume >= 0),
    CHECK (high >= GREATEST(open, close, low)),
    CHECK (low <= LEAST(open, close, high))
) PARTITION BY RANGE (observed_at);

CREATE TABLE IF NOT EXISTS nexora.market_observations_default
    PARTITION OF nexora.market_observations DEFAULT;
CREATE INDEX IF NOT EXISTS ix_market_observations_lookup
    ON nexora.market_observations(tenant_id, instrument_id, interval_code, observed_at DESC);
CREATE INDEX IF NOT EXISTS ix_market_observations_source
    ON nexora.market_observations(tenant_id, source_id, fetched_at DESC);
CREATE INDEX IF NOT EXISTS ix_market_observations_provenance
    ON nexora.market_observations USING GIN(provenance);

CREATE TABLE IF NOT EXISTS nexora.portfolios (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    portfolio_id uuid NOT NULL DEFAULT gen_random_uuid(),
    name text NOT NULL,
    base_currency char(3) NOT NULL,
    mandate jsonb NOT NULL DEFAULT '{}'::jsonb,
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, portfolio_id),
    CHECK (length(trim(name)) BETWEEN 1 AND 200)
);
CREATE INDEX IF NOT EXISTS ix_portfolios_tenant_updated
    ON nexora.portfolios(tenant_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS nexora.portfolio_positions (
    tenant_id uuid NOT NULL,
    portfolio_id uuid NOT NULL,
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    quantity numeric(32,12) NOT NULL,
    cost_basis numeric(32,12) NOT NULL CHECK (cost_basis >= 0),
    currency char(3) NOT NULL,
    as_of timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, portfolio_id, instrument_id),
    FOREIGN KEY (tenant_id, portfolio_id)
      REFERENCES nexora.portfolios(tenant_id, portfolio_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_positions_instrument
    ON nexora.portfolio_positions(tenant_id, instrument_id, as_of DESC);

CREATE TABLE IF NOT EXISTS nexora.audit_events (
    event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    actor_subject text NOT NULL,
    correlation_id text NOT NULL,
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    payload_hash char(64) NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    CHECK (length(trim(actor_subject)) > 0),
    CHECK (length(trim(correlation_id)) > 0),
    CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_audit_tenant_time
    ON nexora.audit_events(tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_audit_correlation
    ON nexora.audit_events(tenant_id, correlation_id);

CREATE OR REPLACE FUNCTION nexora.reject_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'NEXORA audit events are append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_audit_events_immutable ON nexora.audit_events;
CREATE TRIGGER trg_audit_events_immutable
    BEFORE UPDATE OR DELETE ON nexora.audit_events
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_audit_mutation();

-- RLS is forced so table owners are also subject to tenant policies.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['tenant_memberships','market_observations','portfolios',
                           'portfolio_positions','audit_events']
  LOOP
    EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I', t);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
      t
    );
  END LOOP;
END $$;

-- Runtime role grants are intentionally provisioned by deployment/IaC, not this migration.
-- Never grant BYPASSRLS. Set tenant context with SET LOCAL inside each DB transaction.
