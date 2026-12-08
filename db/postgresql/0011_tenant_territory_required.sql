-- NEXORA migration 0011: require an authoritative territory for every tenant.
-- No territory is inferred. Existing tenants must be provisioned from approved
-- legal/contract records before this migration can complete.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM nexora.tenants WHERE territory_code IS NULL
    ) THEN
        RAISE EXCEPTION
            'NEXORA migration 0011 blocked: provision each tenant territory_code from approved legal/contract evidence before retrying';
    END IF;
END $$;

ALTER TABLE nexora.tenants
    ALTER COLUMN territory_code SET NOT NULL;
