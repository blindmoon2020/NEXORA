-- NEXORA migration 0025: tenant-scoped append-only external egress audit.
-- Every outbound allow/deny decision is persisted before the adapter is invoked.

CREATE TABLE IF NOT EXISTS nexora.egress_audit_events (
    tenant_id uuid NOT NULL REFERENCES nexora.tenants(tenant_id),
    audit_id uuid NOT NULL DEFAULT gen_random_uuid(),
    request_id text NOT NULL,
    actor_id text NOT NULL,
    provider_id text NOT NULL,
    classification text NOT NULL
        CHECK (classification IN ('public','internal','confidential','restricted')),
    destination text NOT NULL
        CHECK (destination IN ('external_vendor','external_ai')),
    allowed boolean NOT NULL,
    reasons jsonb NOT NULL,
    occurred_at timestamptz NOT NULL,
    persisted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id,audit_id),
    CHECK (length(trim(request_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(actor_id)) BETWEEN 1 AND 200),
    CHECK (length(trim(provider_id)) BETWEEN 1 AND 200),
    CHECK (jsonb_typeof(reasons)='array')
);

CREATE INDEX IF NOT EXISTS ix_egress_audit_tenant_time
    ON nexora.egress_audit_events(tenant_id,occurred_at DESC,audit_id DESC);
CREATE INDEX IF NOT EXISTS ix_egress_audit_request
    ON nexora.egress_audit_events(tenant_id,request_id);

ALTER TABLE nexora.egress_audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE nexora.egress_audit_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS egress_audit_tenant_isolation ON nexora.egress_audit_events;
CREATE POLICY egress_audit_tenant_isolation ON nexora.egress_audit_events
    USING (tenant_id=nexora_private.current_tenant_id()::uuid)
    WITH CHECK (tenant_id=nexora_private.current_tenant_id()::uuid);

GRANT SELECT,INSERT ON nexora.egress_audit_events
    TO nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora.reject_egress_audit_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora
AS $function$
BEGIN
    RAISE EXCEPTION 'egress audit records are append-only'
        USING ERRCODE='42501';
END
$function$;
REVOKE ALL ON FUNCTION nexora.reject_egress_audit_mutation() FROM PUBLIC;

DROP TRIGGER IF EXISTS egress_audit_no_update_delete ON nexora.egress_audit_events;
CREATE TRIGGER egress_audit_no_update_delete
BEFORE UPDATE OR DELETE ON nexora.egress_audit_events
FOR EACH ROW EXECUTE FUNCTION nexora.reject_egress_audit_mutation();

DROP TRIGGER IF EXISTS egress_audit_no_truncate ON nexora.egress_audit_events;
CREATE TRIGGER egress_audit_no_truncate
BEFORE TRUNCATE ON nexora.egress_audit_events
FOR EACH STATEMENT EXECUTE FUNCTION nexora.reject_egress_audit_mutation();

REVOKE UPDATE,DELETE,TRUNCATE ON nexora.egress_audit_events
    FROM nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
