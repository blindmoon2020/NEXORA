-- Apply only after all PostgreSQL migrations have completed.
-- Run as the database bootstrap administrator. This file creates NO login users
-- and stores NO passwords. Provision login identities separately in a secret store.
DO $nexora$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_runtime') THEN
        CREATE ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_operations_runtime') THEN
        CREATE ROLE nexora_operations_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_api_runtime') THEN
        CREATE ROLE nexora_api_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_market_data_runtime') THEN
        CREATE ROLE nexora_market_data_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
END
$nexora$;

ALTER ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_operations_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_api_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_market_data_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;

-- Keep the append-only outbox ledger owned by the dedicated paper-execution owner,
-- never by an API/runtime role. This also prevents ownership from bypassing REVOKE.
ALTER TABLE nexora.outbox_audit OWNER TO nexora_paper_execution_owner;
ALTER SEQUENCE nexora.outbox_audit_audit_id_seq OWNER TO nexora_paper_execution_owner;
REVOKE ALL PRIVILEGES ON TABLE nexora.outbox_audit FROM PUBLIC,
    nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
REVOKE ALL PRIVILEGES ON SEQUENCE nexora.outbox_audit_audit_id_seq FROM PUBLIC,
    nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
-- Column-level ACLs survive table-level REVOKE; clear every column capability explicitly.
REVOKE SELECT (audit_id,tenant_id,event_id,action,worker_id,lease_token,
               payload_sha256,previous_hash,entry_hash,recorded_at),
       INSERT (audit_id,tenant_id,event_id,action,worker_id,lease_token,
               payload_sha256,previous_hash,entry_hash,recorded_at),
       UPDATE (audit_id,tenant_id,event_id,action,worker_id,lease_token,
               payload_sha256,previous_hash,entry_hash,recorded_at),
       REFERENCES (audit_id,tenant_id,event_id,action,worker_id,lease_token,
                   payload_sha256,previous_hash,entry_hash,recorded_at)
    ON TABLE nexora.outbox_audit
    FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

-- Revoke any stale/broader grants before applying the reviewed least-privilege set.
-- The API role may append its dedicated egress audit records, but must never
-- mutate or forge the independent transactional outbox audit ledger.
REVOKE ALL PRIVILEGES ON nexora.transactional_outbox,nexora.outbox_inbox,
    nexora.outbox_audit,nexora.outbox_quarantine
    FROM nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
REVOKE ALL PRIVILEGES ON nexora.tenant_rate_limits
    FROM nexora_runtime,nexora_operations_runtime,nexora_api_runtime;
REVOKE ALL PRIVILEGES ON SEQUENCE nexora.outbox_audit_audit_id_seq,
    nexora.outbox_quarantine_quarantine_id_seq
    FROM nexora_runtime,nexora_operations_runtime,nexora_api_runtime;

GRANT USAGE ON SCHEMA nexora TO nexora_runtime;
GRANT SELECT,INSERT ON nexora.transactional_outbox TO nexora_runtime;
GRANT UPDATE (state,available_at,worker_id,lease_token,lease_until,attempts,
              delivered_at,updated_at)
    ON nexora.transactional_outbox TO nexora_runtime;
GRANT SELECT,INSERT ON nexora.outbox_inbox TO nexora_runtime;
-- Paper event validators are read-only; forced RLS binds these reads to the signed tenant.
GRANT SELECT ON nexora.paper_fills,nexora.paper_order_lifecycle_events TO nexora_runtime;
GRANT SELECT ON nexora.outbox_audit TO nexora_runtime;
GRANT SELECT,INSERT ON nexora.outbox_quarantine TO nexora_runtime;
GRANT SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq TO nexora_runtime;
GRANT USAGE,SELECT ON SEQUENCE nexora.outbox_quarantine_quarantine_id_seq TO nexora_runtime;

GRANT USAGE ON SCHEMA nexora TO nexora_operations_runtime;
GRANT SELECT ON nexora.transactional_outbox TO nexora_operations_runtime;
-- Operations requeue is performed only by the authenticated quarantine-release trigger.
GRANT SELECT ON nexora.outbox_quarantine TO nexora_operations_runtime;
GRANT UPDATE (released_at,released_by,release_evidence_sha256)
    ON nexora.outbox_quarantine TO nexora_operations_runtime;
GRANT SELECT ON nexora.outbox_audit TO nexora_operations_runtime;
GRANT SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq TO nexora_operations_runtime;
-- Read-only sequence reconciliation is required by the restore verifier; application
-- roles do not receive USAGE on this accounting sequence and cannot advance it.
GRANT SELECT ON SEQUENCE nexora.paper_accounting_audit_audit_sequence_seq
    TO nexora_runtime,nexora_operations_runtime;

GRANT USAGE ON SCHEMA nexora TO nexora_api_runtime;
GRANT SELECT,INSERT,UPDATE,DELETE ON nexora.tenant_rate_limits TO nexora_api_runtime;
-- The API is read-only for licensed market observations and their entitlement metadata.
-- Forced RLS still limits all tenant-owned rows to the signed transaction context.
GRANT SELECT ON nexora.market_observations,nexora.data_entitlements,nexora.tenants,
    nexora.instruments TO nexora_api_runtime;

-- Dedicated ingestion identity: EXECUTE-only, no direct market-table or entitlement reads.
REVOKE ALL PRIVILEGES ON nexora.market_observations,
    nexora.market_observation_temporal_provenance,nexora.data_entitlements,
    nexora.tenants,nexora.instruments
    FROM PUBLIC,nexora_market_data_runtime;
GRANT USAGE ON SCHEMA nexora,nexora_private TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora.ingest_market_observation(
    timestamptz,uuid,uuid,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric
) TO nexora_market_data_runtime;

-- The versioned public-series rights registry is writable only by the
-- dedicated NOLOGIN security owner; the market-data function owner is read-only.
REVOKE ALL PRIVILEGES ON nexora.public_series_rights_approvals
    FROM PUBLIC,nexora_runtime,nexora_operations_runtime,
         nexora_api_runtime,nexora_market_data_runtime,nexora_market_data_owner;
GRANT SELECT ON nexora.public_series_rights_approvals TO nexora_market_data_owner;
REVOKE ALL ON FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
) FROM PUBLIC,nexora_runtime,nexora_operations_runtime,nexora_api_runtime,
    nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
) TO nexora_market_data_runtime;

-- Deliberately do not grant role membership to a login here. A separately
-- provisioned service identity may SET ROLE only to its own runtime role.
-- Add narrowly scoped grants for each DB-local handler after reviewing its
-- target tables and confirming forced RLS policies are in place.
