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
END
$nexora$;

ALTER ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_operations_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;

GRANT USAGE ON SCHEMA nexora TO nexora_runtime;
GRANT SELECT,INSERT,UPDATE ON nexora.transactional_outbox TO nexora_runtime;
GRANT SELECT,INSERT ON nexora.outbox_inbox TO nexora_runtime;
GRANT SELECT,INSERT ON nexora.outbox_audit TO nexora_runtime;
GRANT SELECT,INSERT ON nexora.outbox_quarantine TO nexora_runtime;
GRANT USAGE,SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq TO nexora_runtime;
GRANT USAGE,SELECT ON SEQUENCE nexora.outbox_quarantine_quarantine_id_seq TO nexora_runtime;

GRANT USAGE ON SCHEMA nexora TO nexora_operations_runtime;
GRANT SELECT,UPDATE ON nexora.transactional_outbox TO nexora_operations_runtime;
GRANT SELECT,UPDATE ON nexora.outbox_quarantine TO nexora_operations_runtime;
GRANT SELECT,INSERT ON nexora.outbox_audit TO nexora_operations_runtime;
GRANT USAGE,SELECT ON SEQUENCE nexora.outbox_audit_audit_id_seq TO nexora_operations_runtime;

-- Deliberately do not grant role membership to a login here. A separately
-- provisioned service identity may SET ROLE only to its own runtime role.
-- Add narrowly scoped grants for each DB-local handler after reviewing its
-- target tables and confirming forced RLS policies are in place.
