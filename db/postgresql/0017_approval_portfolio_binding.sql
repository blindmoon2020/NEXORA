-- Bind each PostgreSQL human approval to one tenant-owned portfolio and instrument.
-- Existing historical/legacy rows remain NULL and cannot enter the strict signed path.
ALTER TABLE nexora.human_approvals
    ADD COLUMN IF NOT EXISTS portfolio_id uuid,
    ADD COLUMN IF NOT EXISTS instrument_id uuid;

ALTER TABLE nexora.human_approvals
    DROP CONSTRAINT IF EXISTS human_approvals_target_pair_consistent;
ALTER TABLE nexora.human_approvals
    ADD CONSTRAINT human_approvals_target_pair_consistent
    CHECK ((portfolio_id IS NULL) = (instrument_id IS NULL));

ALTER TABLE nexora.human_approvals
    DROP CONSTRAINT IF EXISTS human_approvals_signed_target_required;
ALTER TABLE nexora.human_approvals
    ADD CONSTRAINT human_approvals_signed_target_required
    CHECK (evidence_sha256 IS NULL OR (portfolio_id IS NOT NULL AND instrument_id IS NOT NULL));

ALTER TABLE nexora.human_approvals
    DROP CONSTRAINT IF EXISTS human_approvals_portfolio_fk;
ALTER TABLE nexora.human_approvals
    ADD CONSTRAINT human_approvals_portfolio_fk
    FOREIGN KEY (tenant_id, portfolio_id)
    REFERENCES nexora.portfolios(tenant_id, portfolio_id);

ALTER TABLE nexora.human_approvals
    DROP CONSTRAINT IF EXISTS human_approvals_instrument_fk;
ALTER TABLE nexora.human_approvals
    ADD CONSTRAINT human_approvals_instrument_fk
    FOREIGN KEY (instrument_id)
    REFERENCES nexora.instruments(instrument_id);

CREATE INDEX IF NOT EXISTS ix_human_approvals_target
    ON nexora.human_approvals(tenant_id, portfolio_id, instrument_id)
    WHERE portfolio_id IS NOT NULL AND instrument_id IS NOT NULL;
