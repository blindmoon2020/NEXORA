# PostgreSQL Migration and RLS Sweep — 2026-12-13

**Scope:** all 27 files under db/postgresql/*.sql at the current main commit.  
**Method:** file-by-file migration inventory plus static extraction of CREATE TABLE, ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY, policy definitions, and the later signed-context policy rewrites. PostgreSQL 16 CI is the execution evidence; this is not a production role audit.

## Inventory result

- **27** PostgreSQL migration files inspected.
- **41** tables created across the migration sequence.
- **37** tenant-owned tables have ENABLE ROW LEVEL SECURITY and FORCE ROW LEVEL SECURITY.
- **1** global reference table, nexora.instruments, is intentionally not tenant-RLS-scoped because it has no tenant_id. It must remain controlled reference data with read-only runtime access and separately governed writes.
- **3** tables in nexora_private are not tenant-RLS-scoped: tenant_context_keys, tenant_contexts, and revoked_tokens. Direct table privileges are revoked from PUBLIC and application runtime roles; access is through narrow SECURITY DEFINER functions in the private schema.

## RLS and tenant-context controls

1. Migration 0001 enables and forces RLS for the core tenant tables; tenants receives RLS in migration 0023.
2. Migrations 0002, 0005, 0006, 0007, 0009, 0012, 0013, 0014 and 0019 enable/force RLS for the tables they introduce.
3. Migration 0021 rewrites legacy policies that refer to caller-mutable nexora.tenant_id settings to use nexora_private.current_tenant_id(); it also rejects any remaining policy expression that still references the legacy setting.
4. Migration 0023 replaces the tenant-context accessors with signed assertion verification bound to backend PID and transaction ID, and scans/replaces tenant-setting reads inside nexora routines. It also enables and forces RLS on nexora.tenants.
5. Migration 0025 creates tenant-scoped, forced-RLS egress audit storage with append-only mutation guards.
6. Migration 0026 stores token revocations in the private schema, revokes direct runtime table privileges, and exposes only narrow issuer/JTI-hash lookup and scope-guarded revocation functions.
7. Migration 0027 requires a signed outbox:worker scope for outbox state updates, inbox inserts and quarantine inserts; attested dead-to-pending quarantine release uses its separate scope.

## Runtime role grant boundary

ops/staging/free/worker-roles.sql deliberately creates no LOGIN identities and grants only the reviewed outbox, quarantine, audit-sequence and tenant-rate-limit permissions. The egress audit and tenant membership migrations add their narrow table/function grants. The role script explicitly leaves other handler/table grants for separately reviewed deployment statements.

This means the file is a least-privilege starting template, not a complete application permission manifest. Do not claim a fully operational Staging API/worker until every required handler has an explicit grant, each service login can SET ROLE only to its own role, and the live role/pooler state is probed.

## Files inspected

- db/postgresql/0001_core.sql through db/postgresql/0027_outbox_worker_scope_enforcement.sql (all 27 migrations).
- ops/staging/free/worker-roles.sql.
- Key integration evidence: tests/test_postgres_migration_lifecycle.py, tests/test_postgres_integration.py, tests/test_tenant_context.py, tests/test_phase11_runtime_role.py.

## Residual limitations

- Static migration review cannot prove the live PostgreSQL catalog, deployed grants, pooler behaviour, owner membership, KMS/HSM custody, or external audit retention.
- The global instrument master needs controlled source provenance and read-only runtime access; no provider/calendar licence is implied by its existence.
- The private revocation ledger is not RLS-protected by design; safety depends on the private schema ACL, table ACL, SECURITY DEFINER owner and narrow function surface. Those ACLs must be verified in deployed Staging.
- Production role provisioning and external independent database/security sign-off remain open.

**Result:** no missing forced-RLS table was identified among the 37 tenant-owned tables in the migration inventory. Operational role acceptance remains OPEN.
