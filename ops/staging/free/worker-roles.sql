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
END
$nexora$;

ALTER ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_operations_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_api_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;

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

-- Deliberately do not grant role membership to a login here. A separately
-- provisioned service identity may SET ROLE only to its own runtime role.
-- Add narrowly scoped grants for each DB-local handler after reviewing its
-- target tables and confirming forced RLS policies are in place.
