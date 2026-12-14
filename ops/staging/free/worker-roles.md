# Free local PostgreSQL worker role provisioning

This is a local engineering/Staging template, not a deployed service or production credential setup.

1. Start the existing PostgreSQL 16 Compose service from this directory after copying `.env.example` to an untracked `.env` and setting a unique disposable local password.
2. Apply all reviewed migrations using the repository migration runner.
3. Apply `worker-roles.sql` as the local bootstrap administrator. It creates three NOLOGIN, non-superuser, NOBYPASSRLS, NOINHERIT roles:
   - `nexora_runtime`: SELECT/INSERT on outbox and inbox, SELECT on audit, INSERT on quarantine, and UPDATE only on outbox state/lease/retry/delivery columns. It cannot INSERT/UPDATE/DELETE audit rows or attest quarantine release.
   - `nexora_operations_runtime`: SELECT on outbox/quarantine/audit and UPDATE only on quarantine release-attestation columns. It cannot UPDATE outbox state or INSERT audit rows.
   - `nexora_api_runtime`: SELECT/INSERT/UPDATE/DELETE only on the tenant-scoped API rate-limit counter table.
4. Provision separate LOGIN identities outside GitHub and outside the repository. Grant each login only membership in its corresponding NOLOGIN role. Never share the worker, API and operations logins.
5. Apply only the additional per-handler table grants that have been reviewed for tenant RLS and business-effect idempotency.

The worker must connect with `current_user=nexora_runtime`; the API quota service with `current_user=nexora_api_runtime`; and the operations service with `current_user=nexora_operations_runtime`. Provision only the role-specific grants. The code checks worker privilege flags and role memberships at startup. Tenant RLS uses a signed context bound to the PostgreSQL backend PID and transaction ID; changing `nexora.tenant_id` cannot change the active tenant. The signing key is provisioned out-of-band with `scripts/provision_tenant_context_key.py` and supplied through the secret manager, never committed.
The operations service now also requires an injected `OperationalApprovalVerifier` to resolve and verify signed, tenant-bound approval evidence for quarantine release (PR #263). The SHA-256 reference is only an identifier, not a signature. The database trigger enforces the scope and atomically requeues the event/appends the audit record; if the verifier is absent or rejects, the application fails closed. No production verifier is currently supplied. Outbox state transitions also append audit entries from database triggers; `actor_principal` records the PostgreSQL `session_user` LOGIN identity.

The SQL file contains no passwords, login users, cloud credentials or customer data. It does not configure TLS certificates, network ingress, a process manager, backups, KMS/HSM or monitoring. Those remain separate deployment gates. Do not expose this local PostgreSQL port to the public internet.


After role provisioning, run the read-only Stage 5 catalog/ACL audit described in `ops/staging/free/runtime-security-audit.md`. The audit checks all tenant-owned forced-RLS relations, signed-context policies, runtime/security-owner role flags and memberships, SECURITY DEFINER ownership/search_path/PUBLIC grants, private context storage, append-only evidence mutation privileges, sequence privileges and the exact worker/operations column allow-lists. It must pass before any service LOGIN is allowed to connect to Staging.


**Tenant-key deployment blocker (TENANT-KEY-001):** the current PostgreSQL context-key table and verification functions are keyed by key_id only; they do not bind a key to one tenant. A worker holding the shared HMAC key could sign another tenant context. Keep production/multi-tenant worker deployment disabled until an approved migration enforces tenant-bound keys and per-tenant provisioning is independently tested.
