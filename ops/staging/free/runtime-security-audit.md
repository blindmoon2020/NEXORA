# Read-only Stage 5 runtime-security audit

This operator check verifies the deployed PostgreSQL catalog and ACL state after migrations and role provisioning. It does not modify database data or configuration.

## Prerequisites

- PostgreSQL 16 or later with all NEXORA migrations applied.
- `ops/staging/free/worker-roles.sql` applied by the database bootstrap administrator.
- A separate audit LOGIN identity with CONNECT permission and catalog visibility. It must not be a superuser, database owner, or member of an application runtime role. The script only reads pg_catalog metadata and effective privilege functions.
- A protected DSN supplied through the operator's secret manager or environment. Do not commit credentials or paste them into project files.

## Provision the audit LOGIN

Run as the database bootstrap administrator, replacing the database name:

```sql
CREATE ROLE nexora_security_audit
  LOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
  NOCREATEROLE NOCREATEDB NOREPLICATION;
GRANT CONNECT ON DATABASE nexora_staging TO nexora_security_audit;
```

Set its password interactively with psql's `\password nexora_security_audit` command, or configure the approved certificate/IAM authentication method. Do not place a password in SQL files, GitHub, or this repository. The audit identity needs no membership in application roles, no schema USAGE, and no table/sequence grants; the integration test exercises it as a non-superuser LOGIN.

## Run

From the repository root, set `NEXORA_SECURITY_AUDIT_DSN` in the shell from the secret manager, then run:

```bash
psql "$NEXORA_SECURITY_AUDIT_DSN" -v ON_ERROR_STOP=1 \
  -c "BEGIN TRANSACTION READ ONLY" \
  -f ops/staging/free/audit-runtime-security.sql \
  -c "COMMIT"
```

Exit code 0 and the NOTICE message mean all checks in this script passed. Any missing role, unsafe role flag, runtime membership/ownership, RLS policy drift, unsafe SECURITY DEFINER ACL, private context-table grant, audit mutation grant, append-only sequence grant, or widened worker/operations column allow-list raises an exception and returns a non-zero psql exit code.

## What it verifies

- NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT and no role escalation edges for runtime/security-owner roles.
- Safe LOGIN membership options for any separately provisioned service identities.
- Forced RLS and tenant-context-bound permissive policies for every tenant_id relation, including `nexora.tenants`.
- No legacy mutable tenant-GUC identity in policies or database routines.
- SECURITY DEFINER owners, pinned search_path and no PUBLIC EXECUTE.
- No runtime access to private tenant-context keys/assertions.
- No direct runtime INSERT/UPDATE/DELETE/TRUNCATE or sequence advancement of the outbox audit chain or append-only evidence tables; private context schema/table ownership is also checked.
- Exact worker outbox and operations quarantine-release UPDATE column allow-lists.
- Security-invoker views and no runtime reads of materialized views.

## Limits

This is a catalog/ACL audit, not a penetration test and not proof of actual login authentication, TLS, KMS/HSM custody, off-site immutable audit storage, network isolation, backup restore, alerting, or independent Security/Risk/Database approval. Run separate connection-level integration tests and independent operational reviews. A database superuser or administrator can alter in-database catalogs and audit rows; an external immutable audit anchor is required to detect/withstand privileged database compromise.


## Additional mandatory gate — tenant-bound context keys

The current tenant_context_keys table has no tenant_id binding, and the context establishment/verification functions resolve by key_id only. This is TENANT-KEY-001 (Critical). The current catalog audit checks private-table ownership and grants but does not prove that a signing key is authorized for exactly one tenant. Do not accept Stage 5 tenant isolation or activate multi-tenant workers until the approved migration adds tenant binding, rejects legacy unbound keys, and this audit verifies the constraint and cross-tenant negative tests.

The operations API also requires a configured OperationalApprovalVerifier for kill-switch resume, reconciliation resolution and quarantine release (PR #263). A hash reference is not itself a signature; production verifier deployment remains an external gate.
