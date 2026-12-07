-- NEXORA migration 0004: stable tenant portfolio keyset pagination index.
-- Apply after migrations 0001–0003.
CREATE INDEX IF NOT EXISTS ix_portfolios_keyset
    ON nexora.portfolios (tenant_id, updated_at DESC, portfolio_id DESC);
