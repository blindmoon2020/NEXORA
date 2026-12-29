#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf '[nexora-tenant-worker] ERROR: %s\n' "$*" >&2; exit 1; }
command -v psql >/dev/null 2>&1 || fail "psql is required"
psql --no-psqlrc --set=ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE nexora_lab_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE ROLE nexora_lab_worker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE SCHEMA worker_lab AUTHORIZATION nexora_lab_owner;
SET ROLE nexora_lab_owner;
CREATE TABLE worker_lab.paper_events (
  tenant_id uuid NOT NULL,
  event_id uuid NOT NULL,
  payload text NOT NULL,
  PRIMARY KEY (tenant_id, event_id)
);
ALTER TABLE worker_lab.paper_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE worker_lab.paper_events FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON worker_lab.paper_events
  USING (tenant_id = NULLIF(current_setting('nexora.tenant_id', true), '')::uuid)
  WITH CHECK (tenant_id = NULLIF(current_setting('nexora.tenant_id', true), '')::uuid);
RESET ROLE;
GRANT USAGE ON SCHEMA worker_lab TO nexora_lab_worker;
GRANT SELECT, INSERT ON worker_lab.paper_events TO nexora_lab_worker;
INSERT INTO worker_lab.paper_events VALUES
 ('11111111-1111-4111-8111-111111111111','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','tenant-a'),
 ('22222222-2222-4222-8222-222222222222','bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb','tenant-b');
SET ROLE nexora_lab_worker;
SET nexora.tenant_id = '11111111-1111-4111-8111-111111111111';
DO $$
DECLARE visible_rows integer;
BEGIN
  SELECT count(*) INTO visible_rows FROM worker_lab.paper_events;
  IF visible_rows <> 1 THEN
    RAISE EXCEPTION 'Tenant A should see exactly one row, saw %', visible_rows;
  END IF;
  IF EXISTS (
    SELECT 1 FROM worker_lab.paper_events
    WHERE tenant_id = '22222222-2222-4222-8222-222222222222'
  ) THEN
    RAISE EXCEPTION 'Cross-tenant read was not isolated';
  END IF;
  BEGIN
    INSERT INTO worker_lab.paper_events VALUES
      ('22222222-2222-4222-8222-222222222222','cccccccc-cccc-4ccc-8ccc-cccccccccccc','forged');
    RAISE EXCEPTION 'Cross-tenant insert unexpectedly succeeded';
  EXCEPTION WHEN insufficient_privilege THEN
    NULL;
  END;
  BEGIN
    EXECUTE 'CREATE TABLE worker_lab.worker_must_not_ddl (id integer)';
    RAISE EXCEPTION 'Worker unexpectedly has DDL permission';
  EXCEPTION WHEN insufficient_privilege THEN
    NULL;
  END;
END $$;
RESET ROLE;
DO $$
BEGIN
  IF has_database_privilege('nexora_lab_worker', current_database(), 'CREATE') THEN
    RAISE EXCEPTION 'Worker unexpectedly has database CREATE privilege';
  END IF;
  IF has_table_privilege('nexora_lab_worker', 'worker_lab.paper_events', 'DELETE')
     OR has_table_privilege('nexora_lab_worker', 'worker_lab.paper_events', 'TRUNCATE')
     OR has_table_privilege('nexora_lab_worker', 'worker_lab.paper_events', 'UPDATE') THEN
    RAISE EXCEPTION 'Worker has an unapproved write privilege';
  END IF;
END $$;
SQL
printf '[nexora-tenant-worker] PASS: RLS tenant scoping, cross-tenant read/write rejection, and worker least-privilege checks.\n'
printf '[nexora-tenant-worker] NOTE: This isolated fixture validates PostgreSQL primitives; production application tenant context propagation and bypass resistance require separate code-path tests.\n'
