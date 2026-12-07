-- NEXORA PostgreSQL core schema
-- Target: PostgreSQL 15+. Apply in isolated staging before any deployment.
-- Tenant context is set only by trusted server code after authentication and membership verification.

CREATE SCHEMA IF NOT EXISTS nexora;

CREATE TABLE IF NOT EXISTS nexora.tenants (
    tenant_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_key text NOT NULL UNIQUE,
    display_name text NOT NULL,
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended', 'closed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (length(trim(tenant_key)) BETWEEN 2 AND 100),
    CHECK (length(trim(display_name)) BETWEEN 1 AND 200)
);

CREATE TABLE IF NOT EXISTS nexora.tenant_memberships (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    subject_id text NOT NULL,
    role_code text NOT NULL
        CHECK (role_code IN ('viewer', 'analyst', 'portfolio_manager', 'risk_officer', 'tenant_admin')),
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, subject_id),
    CHECK (length(trim(subject_id)) > 0)
);
CREATE INDEX IF NOT EXISTS ix_memberships_subject_status
    ON nexora.tenant_memberships(subject_id, status);

CREATE TABLE IF NOT EXISTS nexora.instruments (
    instrument_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    canonical_symbol text NOT NULL UNIQUE,
    asset_class text NOT NULL
        CHECK (asset_class IN ('equity', 'etf', 'fx', 'fixed_income', 'commodity', 'crypto', 'fund', 'index', 'other')),
    quote_currency char(3) NOT NULL,
    active boolean NOT NULL DEFAULT true,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (canonical_symbol = upper(trim(canonical_symbol)))
);

CREATE TABLE IF NOT EXISTS nexora.market_observations (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    observed_at timestamptz NOT NULL,
    observation_id uuid NOT NULL DEFAULT gen_random_uuid(),
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    interval_code text NOT NULL,
    source_id text NOT NULL,
    fetched_at timestamptz NOT NULL,
    open numeric(28, 10) NOT NULL,
    high numeric(28, 10) NOT NULL,
    low numeric(28, 10) NOT NULL,
    close numeric(28, 10) NOT NULL,
    volume numeric(32, 10) NOT NULL DEFAULT 0,
    quality_status text NOT NULL DEFAULT 'unverified'
        CHECK (quality_status IN ('unverified', 'accepted', 'rejected', 'quarantined')),
    provenance jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (tenant_id, observed_at, observation_id),
    UNIQUE (tenant_id, instrument_id, interval_code, observed_at, source_id),
    CHECK (fetched_at >= observed_at),
    CHECK (open > 0 AND high > 0 AND low > 0 AND close > 0 AND volume >= 0),
    CHECK (high >= GREATEST(open, close, low)),
    CHECK (low <= LEAST(open, close, high)),
    CHECK (length(trim(interval_code)) > 0 AND length(trim(source_id)) > 0)
) PARTITION BY RANGE (observed_at);

CREATE TABLE IF NOT EXISTS nexora.market_observations_default
    PARTITION OF nexora.market_observations DEFAULT;
CREATE INDEX IF NOT EXISTS ix_market_observations_lookup
    ON nexora.market_observations(tenant_id, instrument_id, interval_code, observed_at DESC);
CREATE INDEX IF NOT EXISTS ix_market_observations_source
    ON nexora.market_observations(tenant_id, source_id, fetched_at DESC);
CREATE INDEX IF NOT EXISTS ix_market_observations_provenance
    ON nexora.market_observations USING GIN(provenance);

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
    CHECK (retention_until IS NULL OR retention_until <= valid_until),
    CHECK (agreement_hash ~ '^[0-9a-f]{64}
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
    quantity numeric(32, 12) NOT NULL,
    cost_basis numeric(32, 12) NOT NULL CHECK (cost_basis >= 0),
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

CREATE TABLE IF NOT EXISTS nexora.research_runs (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    research_run_id uuid NOT NULL DEFAULT gen_random_uuid(),
    experiment_hash char(64) NOT NULL,
    dataset_snapshot_hash char(64) NOT NULL,
    configuration_hash char(64) NOT NULL,
    status text NOT NULL
        CHECK (status IN ('registered', 'running', 'completed', 'failed', 'rejected')),
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (tenant_id, research_run_id),
    CHECK (experiment_hash ~ '^[0-9a-f]{64}$'),
    CHECK (dataset_snapshot_hash ~ '^[0-9a-f]{64}$'),
    CHECK (configuration_hash ~ '^[0-9a-f]{64}$'),
    CHECK (completed_at IS NULL OR completed_at >= started_at)
);
CREATE INDEX IF NOT EXISTS ix_research_runs_tenant_time
    ON nexora.research_runs(tenant_id, started_at DESC);

CREATE TABLE IF NOT EXISTS nexora.model_decisions (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    decision_id uuid NOT NULL DEFAULT gen_random_uuid(),
    correlation_id text NOT NULL,
    model_provider text NOT NULL,
    model_version text NOT NULL,
    input_classification text NOT NULL
        CHECK (input_classification IN ('public', 'internal', 'confidential', 'restricted')),
    input_hash char(64) NOT NULL,
    output_hash char(64) NOT NULL,
    evidence_lineage jsonb NOT NULL DEFAULT '[]'::jsonb,
    disagreement_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, decision_id),
    CHECK (length(trim(correlation_id)) > 0),
    CHECK (input_hash ~ '^[0-9a-f]{64}$'),
    CHECK (output_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_model_decisions_correlation
    ON nexora.model_decisions(tenant_id, correlation_id);
CREATE INDEX IF NOT EXISTS ix_model_decisions_time
    ON nexora.model_decisions(tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS nexora.risk_snapshots (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    account_key text NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    state_hash char(64) NOT NULL,
    state jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, account_key, version),
    CHECK (length(trim(account_key)) > 0),
    CHECK (state_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_risk_snapshots_latest
    ON nexora.risk_snapshots(tenant_id, account_key, version DESC);

CREATE TABLE IF NOT EXISTS nexora.human_approvals (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    approval_id uuid NOT NULL DEFAULT gen_random_uuid(),
    nonce_hash char(64) NOT NULL,
    initiator_subject text NOT NULL,
    approver_subject text NOT NULL,
    decision_hash char(64) NOT NULL,
    action_scope text NOT NULL,
    authentication_strength text NOT NULL
        CHECK (authentication_strength IN ('mfa', 'hardware_key', 'qualified_signature')),
    mfa_verified_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, approval_id),
    UNIQUE (tenant_id, nonce_hash),
    CHECK (nonce_hash ~ '^[0-9a-f]{64}$'),
    CHECK (decision_hash ~ '^[0-9a-f]{64}$'),
    CHECK (length(trim(initiator_subject)) > 0),
    CHECK (length(trim(approver_subject)) > 0),
    CHECK (length(trim(action_scope)) > 0),
    CHECK (initiator_subject <> approver_subject),
    CHECK (expires_at > created_at),
    CHECK (mfa_verified_at <= created_at)
);
CREATE INDEX IF NOT EXISTS ix_approvals_expiry
    ON nexora.human_approvals(tenant_id, expires_at) WHERE consumed_at IS NULL;

CREATE TABLE IF NOT EXISTS nexora.paper_orders (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    order_id uuid NOT NULL DEFAULT gen_random_uuid(),
    portfolio_id uuid NOT NULL,
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    approval_id uuid NOT NULL,
    idempotency_key text NOT NULL,
    decision_hash char(64) NOT NULL,
    side text NOT NULL CHECK (side IN ('buy', 'sell')),
    quantity numeric(32, 12) NOT NULL CHECK (quantity > 0),
    order_status text NOT NULL
        CHECK (order_status IN ('pending', 'accepted', 'partially_filled', 'filled', 'cancelled', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, order_id),
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES nexora.portfolios(tenant_id, portfolio_id),
    FOREIGN KEY (tenant_id, approval_id)
        REFERENCES nexora.human_approvals(tenant_id, approval_id),
    CHECK (length(trim(idempotency_key)) BETWEEN 8 AND 200),
    CHECK (decision_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_paper_orders_portfolio_time
    ON nexora.paper_orders(tenant_id, portfolio_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_paper_orders_status_time
    ON nexora.paper_orders(tenant_id, order_status, created_at DESC);

CREATE TABLE IF NOT EXISTS nexora.paper_fills (
    tenant_id uuid NOT NULL,
    fill_id uuid NOT NULL DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL,
    execution_price numeric(28, 10) NOT NULL CHECK (execution_price > 0),
    executed_quantity numeric(32, 12) NOT NULL CHECK (executed_quantity > 0),
    fee_amount numeric(28, 10) NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),
    fee_currency char(3) NOT NULL,
    executed_at timestamptz NOT NULL,
    provider_execution_ref text,
    PRIMARY KEY (tenant_id, fill_id),
    FOREIGN KEY (tenant_id, order_id)
        REFERENCES nexora.paper_orders(tenant_id, order_id),
    UNIQUE (tenant_id, provider_execution_ref)
);
CREATE INDEX IF NOT EXISTS ix_paper_fills_order_time
    ON nexora.paper_fills(tenant_id, order_id, executed_at);

CREATE OR REPLACE FUNCTION nexora.reject_immutable_event_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'NEXORA immutable evidence rows cannot be changed';
END;
$$;

CREATE OR REPLACE FUNCTION nexora.guard_approval_consumption()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.consumed_at IS NOT NULL OR NEW.consumed_at IS NULL
       OR (to_jsonb(OLD) - 'consumed_at') <> (to_jsonb(NEW) - 'consumed_at') THEN
        RAISE EXCEPTION 'approval evidence is immutable except for one-time consumption';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION nexora.guard_paper_order_transition()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (to_jsonb(OLD) - ARRAY['order_status', 'updated_at'])
       <> (to_jsonb(NEW) - ARRAY['order_status', 'updated_at']) THEN
        RAISE EXCEPTION 'paper order decision fields are immutable';
    END IF;
    IF NEW.order_status <> OLD.order_status AND NOT (
        (OLD.order_status = 'pending' AND NEW.order_status IN
            ('accepted', 'partially_filled', 'filled', 'cancelled', 'rejected'))
        OR (OLD.order_status = 'accepted' AND NEW.order_status IN
            ('partially_filled', 'filled', 'cancelled', 'rejected'))
        OR (OLD.order_status = 'partially_filled' AND NEW.order_status IN
            ('partially_filled', 'filled', 'cancelled'))
    ) THEN
        RAISE EXCEPTION 'invalid paper order status transition: % -> %',
            OLD.order_status, NEW.order_status;
    END IF;
    NEW.updated_at = clock_timestamp();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_events_immutable ON nexora.audit_events;
CREATE TRIGGER trg_audit_events_immutable
    BEFORE UPDATE OR DELETE ON nexora.audit_events
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS trg_model_decisions_immutable ON nexora.model_decisions;
CREATE TRIGGER trg_model_decisions_immutable
    BEFORE UPDATE OR DELETE ON nexora.model_decisions
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS trg_paper_fills_immutable ON nexora.paper_fills;
CREATE TRIGGER trg_paper_fills_immutable
    BEFORE UPDATE OR DELETE ON nexora.paper_fills
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS trg_approval_consumption_only ON nexora.human_approvals;
CREATE TRIGGER trg_approval_consumption_only
    BEFORE UPDATE ON nexora.human_approvals
    FOR EACH ROW EXECUTE FUNCTION nexora.guard_approval_consumption();

DROP TRIGGER IF EXISTS trg_paper_order_transition ON nexora.paper_orders;
CREATE TRIGGER trg_paper_order_transition
    BEFORE UPDATE ON nexora.paper_orders
    FOR EACH ROW EXECUTE FUNCTION nexora.guard_paper_order_transition();

-- RLS is forced so table owners are also subject to tenant policies.
DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'tenant_memberships',
        'market_observations',
        'market_observations_default',
        'data_entitlements',
        'portfolios',
        'portfolio_positions',
        'audit_events',
        'research_runs',
        'model_decisions',
        'risk_snapshots',
        'human_approvals',
        'paper_orders',
        'paper_fills'
    ]
    LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I', table_name);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            table_name
        );
    END LOOP;
END $$;

-- Runtime role grants are provisioned by deployment/IaC after review.
-- Never grant BYPASSRLS to application roles. Set tenant context with SET LOCAL per transaction.
),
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
    quantity numeric(32, 12) NOT NULL,
    cost_basis numeric(32, 12) NOT NULL CHECK (cost_basis >= 0),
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

CREATE TABLE IF NOT EXISTS nexora.research_runs (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    research_run_id uuid NOT NULL DEFAULT gen_random_uuid(),
    experiment_hash char(64) NOT NULL,
    dataset_snapshot_hash char(64) NOT NULL,
    configuration_hash char(64) NOT NULL,
    status text NOT NULL
        CHECK (status IN ('registered', 'running', 'completed', 'failed', 'rejected')),
    started_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (tenant_id, research_run_id),
    CHECK (experiment_hash ~ '^[0-9a-f]{64}$'),
    CHECK (dataset_snapshot_hash ~ '^[0-9a-f]{64}$'),
    CHECK (configuration_hash ~ '^[0-9a-f]{64}$'),
    CHECK (completed_at IS NULL OR completed_at >= started_at)
);
CREATE INDEX IF NOT EXISTS ix_research_runs_tenant_time
    ON nexora.research_runs(tenant_id, started_at DESC);

CREATE TABLE IF NOT EXISTS nexora.model_decisions (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    decision_id uuid NOT NULL DEFAULT gen_random_uuid(),
    correlation_id text NOT NULL,
    model_provider text NOT NULL,
    model_version text NOT NULL,
    input_classification text NOT NULL
        CHECK (input_classification IN ('public', 'internal', 'confidential', 'restricted')),
    input_hash char(64) NOT NULL,
    output_hash char(64) NOT NULL,
    evidence_lineage jsonb NOT NULL DEFAULT '[]'::jsonb,
    disagreement_summary jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, decision_id),
    CHECK (length(trim(correlation_id)) > 0),
    CHECK (input_hash ~ '^[0-9a-f]{64}$'),
    CHECK (output_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_model_decisions_correlation
    ON nexora.model_decisions(tenant_id, correlation_id);
CREATE INDEX IF NOT EXISTS ix_model_decisions_time
    ON nexora.model_decisions(tenant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS nexora.risk_snapshots (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    account_key text NOT NULL,
    version bigint NOT NULL CHECK (version > 0),
    state_hash char(64) NOT NULL,
    state jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, account_key, version),
    CHECK (length(trim(account_key)) > 0),
    CHECK (state_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_risk_snapshots_latest
    ON nexora.risk_snapshots(tenant_id, account_key, version DESC);

CREATE TABLE IF NOT EXISTS nexora.human_approvals (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    approval_id uuid NOT NULL DEFAULT gen_random_uuid(),
    nonce_hash char(64) NOT NULL,
    initiator_subject text NOT NULL,
    approver_subject text NOT NULL,
    decision_hash char(64) NOT NULL,
    action_scope text NOT NULL,
    authentication_strength text NOT NULL
        CHECK (authentication_strength IN ('mfa', 'hardware_key', 'qualified_signature')),
    mfa_verified_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, approval_id),
    UNIQUE (tenant_id, nonce_hash),
    CHECK (nonce_hash ~ '^[0-9a-f]{64}$'),
    CHECK (decision_hash ~ '^[0-9a-f]{64}$'),
    CHECK (length(trim(initiator_subject)) > 0),
    CHECK (length(trim(approver_subject)) > 0),
    CHECK (length(trim(action_scope)) > 0),
    CHECK (initiator_subject <> approver_subject),
    CHECK (expires_at > created_at),
    CHECK (mfa_verified_at <= created_at)
);
CREATE INDEX IF NOT EXISTS ix_approvals_expiry
    ON nexora.human_approvals(tenant_id, expires_at) WHERE consumed_at IS NULL;

CREATE TABLE IF NOT EXISTS nexora.paper_orders (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    order_id uuid NOT NULL DEFAULT gen_random_uuid(),
    portfolio_id uuid NOT NULL,
    instrument_id uuid NOT NULL REFERENCES nexora.instruments(instrument_id),
    approval_id uuid NOT NULL,
    idempotency_key text NOT NULL,
    decision_hash char(64) NOT NULL,
    side text NOT NULL CHECK (side IN ('buy', 'sell')),
    quantity numeric(32, 12) NOT NULL CHECK (quantity > 0),
    order_status text NOT NULL
        CHECK (order_status IN ('pending', 'accepted', 'partially_filled', 'filled', 'cancelled', 'rejected')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, order_id),
    UNIQUE (tenant_id, idempotency_key),
    FOREIGN KEY (tenant_id, portfolio_id)
        REFERENCES nexora.portfolios(tenant_id, portfolio_id),
    FOREIGN KEY (tenant_id, approval_id)
        REFERENCES nexora.human_approvals(tenant_id, approval_id),
    CHECK (length(trim(idempotency_key)) BETWEEN 8 AND 200),
    CHECK (decision_hash ~ '^[0-9a-f]{64}$')
);
CREATE INDEX IF NOT EXISTS ix_paper_orders_portfolio_time
    ON nexora.paper_orders(tenant_id, portfolio_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_paper_orders_status_time
    ON nexora.paper_orders(tenant_id, order_status, created_at DESC);

CREATE TABLE IF NOT EXISTS nexora.paper_fills (
    tenant_id uuid NOT NULL,
    fill_id uuid NOT NULL DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL,
    execution_price numeric(28, 10) NOT NULL CHECK (execution_price > 0),
    executed_quantity numeric(32, 12) NOT NULL CHECK (executed_quantity > 0),
    fee_amount numeric(28, 10) NOT NULL DEFAULT 0 CHECK (fee_amount >= 0),
    fee_currency char(3) NOT NULL,
    executed_at timestamptz NOT NULL,
    provider_execution_ref text,
    PRIMARY KEY (tenant_id, fill_id),
    FOREIGN KEY (tenant_id, order_id)
        REFERENCES nexora.paper_orders(tenant_id, order_id),
    UNIQUE (tenant_id, provider_execution_ref)
);
CREATE INDEX IF NOT EXISTS ix_paper_fills_order_time
    ON nexora.paper_fills(tenant_id, order_id, executed_at);

CREATE OR REPLACE FUNCTION nexora.reject_immutable_event_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'NEXORA immutable evidence rows cannot be changed';
END;
$$;

CREATE OR REPLACE FUNCTION nexora.guard_approval_consumption()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.consumed_at IS NOT NULL OR NEW.consumed_at IS NULL
       OR (to_jsonb(OLD) - 'consumed_at') <> (to_jsonb(NEW) - 'consumed_at') THEN
        RAISE EXCEPTION 'approval evidence is immutable except for one-time consumption';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION nexora.guard_paper_order_transition()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (to_jsonb(OLD) - ARRAY['order_status', 'updated_at'])
       <> (to_jsonb(NEW) - ARRAY['order_status', 'updated_at']) THEN
        RAISE EXCEPTION 'paper order decision fields are immutable';
    END IF;
    IF NEW.order_status <> OLD.order_status AND NOT (
        (OLD.order_status = 'pending' AND NEW.order_status IN
            ('accepted', 'partially_filled', 'filled', 'cancelled', 'rejected'))
        OR (OLD.order_status = 'accepted' AND NEW.order_status IN
            ('partially_filled', 'filled', 'cancelled', 'rejected'))
        OR (OLD.order_status = 'partially_filled' AND NEW.order_status IN
            ('partially_filled', 'filled', 'cancelled'))
    ) THEN
        RAISE EXCEPTION 'invalid paper order status transition: % -> %',
            OLD.order_status, NEW.order_status;
    END IF;
    NEW.updated_at = clock_timestamp();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_audit_events_immutable ON nexora.audit_events;
CREATE TRIGGER trg_audit_events_immutable
    BEFORE UPDATE OR DELETE ON nexora.audit_events
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS trg_model_decisions_immutable ON nexora.model_decisions;
CREATE TRIGGER trg_model_decisions_immutable
    BEFORE UPDATE OR DELETE ON nexora.model_decisions
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS trg_paper_fills_immutable ON nexora.paper_fills;
CREATE TRIGGER trg_paper_fills_immutable
    BEFORE UPDATE OR DELETE ON nexora.paper_fills
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_immutable_event_mutation();

DROP TRIGGER IF EXISTS trg_approval_consumption_only ON nexora.human_approvals;
CREATE TRIGGER trg_approval_consumption_only
    BEFORE UPDATE ON nexora.human_approvals
    FOR EACH ROW EXECUTE FUNCTION nexora.guard_approval_consumption();

DROP TRIGGER IF EXISTS trg_paper_order_transition ON nexora.paper_orders;
CREATE TRIGGER trg_paper_order_transition
    BEFORE UPDATE ON nexora.paper_orders
    FOR EACH ROW EXECUTE FUNCTION nexora.guard_paper_order_transition();

-- RLS is forced so table owners are also subject to tenant policies.
DO $$
DECLARE
    table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'tenant_memberships',
        'market_observations',
        'market_observations_default',
        'portfolios',
        'portfolio_positions',
        'audit_events',
        'research_runs',
        'model_decisions',
        'risk_snapshots',
        'human_approvals',
        'paper_orders',
        'paper_fills'
    ]
    LOOP
        EXECUTE format('ALTER TABLE nexora.%I ENABLE ROW LEVEL SECURITY', table_name);
        EXECUTE format('ALTER TABLE nexora.%I FORCE ROW LEVEL SECURITY', table_name);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON nexora.%I', table_name);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON nexora.%I USING (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = NULLIF(current_setting(''nexora.tenant_id'', true), '''')::uuid)',
            table_name
        );
    END LOOP;
END $$;

-- Runtime role grants are provisioned by deployment/IaC after review.
-- Never grant BYPASSRLS to application roles. Set tenant context with SET LOCAL per transaction.
