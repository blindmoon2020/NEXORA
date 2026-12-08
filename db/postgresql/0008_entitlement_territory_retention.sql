-- NEXORA migration 0008: enforce tenant territory and bounded entitlement retention.
-- Existing tenants without an authoritative territory remain unlicensed until provisioned.
ALTER TABLE nexora.tenants
    ADD COLUMN IF NOT EXISTS territory_code char(2);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM nexora.data_entitlements
        WHERE retention_until IS NULL
    ) THEN
        RAISE EXCEPTION
            'NEXORA migration 0008 blocked: every existing entitlement requires an explicit retention_until; remediate contract-backed dates before retrying';
    END IF;
END $$;

ALTER TABLE nexora.data_entitlements
    ALTER COLUMN retention_until SET NOT NULL;

ALTER TABLE nexora.data_entitlements
    DROP CONSTRAINT IF EXISTS data_entitlements_retention_window_check;

ALTER TABLE nexora.data_entitlements
    ADD CONSTRAINT data_entitlements_retention_window_check
    CHECK (retention_until > valid_from AND retention_until <= valid_until);

ALTER TABLE nexora.tenants
    DROP CONSTRAINT IF EXISTS tenants_territory_code_check;

ALTER TABLE nexora.tenants
    ADD CONSTRAINT tenants_territory_code_check
    CHECK (territory_code IS NULL OR territory_code ~ '^[A-Z]{2}$');
