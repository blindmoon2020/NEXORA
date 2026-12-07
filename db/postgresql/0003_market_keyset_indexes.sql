-- NEXORA migration 0003: stable keyset pagination index for accepted market data.
-- Apply after 0001_core.sql and 0002_data_entitlements.sql.
-- The leading columns scope each query to one tenant/instrument/interval; the
-- descending timestamp + UUID pair provides deterministic cursor ordering.
CREATE INDEX IF NOT EXISTS ix_market_observations_keyset
    ON nexora.market_observations
       (tenant_id, instrument_id, interval_code, observed_at DESC, observation_id DESC);
