# Free local PostgreSQL worker role provisioning

This is a local engineering/Staging template, not a deployed service or production credential setup.

1. Start the existing PostgreSQL 16 Compose service from this directory after copying `.env.example` to an untracked `.env` and setting a unique disposable local password.
2. Apply all reviewed migrations using the repository migration runner.
3. Apply `worker-roles.sql` as the local bootstrap administrator. It creates three NOLOGIN, non-superuser, NOBYPASSRLS, NOINHERIT roles:
   - `nexora_runtime`: SELECT/INSERT on outbox and inbox, SELECT on audit, INSERT on quarantine, and UPDATE only on outbox state/lease/retry/delivery columns. It cannot INSERT/UPDATE/DELETE audit rows or attest quarantine release.
   - `nexora_operations_runtime`: SELECT on outbox/quarantine/audit and UPDATE only on quarantine release-attestation columns. It cannot UPDATE outbox state or INSERT audit rows.
   - `nexora_api_runtime`: SELECT/INSERT/UPDATE/DELETE on the tenant-scoped API rate-limit counter table, plus SELECT-only access to tenant-RLS market observations, data entitlements and tenant metadata for the read API.
   - `nexora_market_data_runtime`: EXECUTE-only access to the licensed market-observation ingestion function; no direct SELECT/INSERT/UPDATE/DELETE on market-data or entitlement tables.
4. Provision separate LOGIN identities outside GitHub and outside the repository. Grant each login only membership in its corresponding NOLOGIN role. Never share the worker, API and operations logins.
5. Apply only the additional per-handler table grants that have been reviewed for tenant RLS and business-effect idempotency.

The worker must connect with `current_user=nexora_runtime`; the API quota/read service with `current_user=nexora_api_runtime`; the dedicated market-data ingestion worker with `current_user=nexora_market_data_runtime`; and the operations service with `current_user=nexora_operations_runtime`. Provision only the role-specific grants. The code checks worker privilege flags and role memberships at startup. Tenant RLS uses a signed context bound to the PostgreSQL backend PID and transaction ID; changing `nexora.tenant_id` cannot change the active tenant. The tenant-specific root signing secret is provisioned out-of-band with `scripts/provision_tenant_context_key.py` and supplied through the secret manager, never committed. The provisioner stores SHA-256(root secret || canonical tenant UUID), matching API, PostgreSQL, Outbox and Restore signing derivation. Migrations 0028 and 0030 enforce tenant binding and unique stored signing material.
The operations service and database trigger both require the signed `outbox:quarantine:release` scope, the authenticated subject, and a release-evidence SHA-256 reference. The trigger atomically requeues the event and appends the audit record. Outbox state transitions also append audit entries from database triggers; `actor_principal` records the PostgreSQL `session_user` LOGIN identity.

The SQL file contains no passwords, login users, cloud credentials or customer data. It does not configure TLS certificates, network ingress, a process manager, backups, KMS/HSM or monitoring. Those remain separate deployment gates. Do not expose this local PostgreSQL port to the public internet.


After role provisioning, run the read-only Stage 5 catalog/ACL audit described in `ops/staging/free/runtime-security-audit.md`. The audit checks all tenant-owned forced-RLS relations, signed-context policies, runtime/security-owner role flags and memberships, SECURITY DEFINER ownership/search_path/PUBLIC grants, private context storage, append-only evidence mutation privileges, sequence privileges and the exact worker/operations column allow-lists. It must pass before any service LOGIN is allowed to connect to Staging.


The market-data ingestion role calls only `nexora.ingest_market_observation(...)`. The function runs as the dedicated NOLOGIN `nexora_market_data_owner`, which is not a table owner and does not bypass RLS. It reads and locks the matching entitlement row inside the same transaction as the insert. The owner has only SELECT plus UPDATE on the non-business `created_at` column (required by PostgreSQL for `FOR SHARE`), SELECT on tenant/instrument metadata, and INSERT on market observations. The function itself has a pinned search path, checks the signed `market_data:write` scope and tenant context, and writes the entitlement ID/agreement hash into provenance. The market-data runtime identity receives no direct table grants.
