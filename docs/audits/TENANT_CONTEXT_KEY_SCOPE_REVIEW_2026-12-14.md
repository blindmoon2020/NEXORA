# Tenant Context Signing-Key Scope Review — 2026-12-14

**Scope:** tenant-context Python signer, PostgreSQL key table and SECURITY DEFINER functions, runtime-role tests, API/outbox integration tests and systemd worker configuration.
**Decision:** current tenant-context HMAC key storage is not tenant-bound. This is a cross-tenant isolation blocker and requires a separately approved schema/provisioning change.

## Verified implementation

- Python signs a canonical payload containing tenant ID, subject, scopes, backend PID, transaction ID, issue time, nonce and key ID.
- PostgreSQL validates the signature, transaction binding, key active/revoked state and role/scope.
- Runtime roles cannot directly SELECT or mutate the private key/context tables; they call restricted SECURITY DEFINER functions.
- Worker deployment loads an HMAC key through systemd credentials and pins a configured tenant ID in environment.
- Existing PostgreSQL integration tests exercise key rotation/revocation, tenant RLS, role restrictions and transaction replay.

## Critical finding

**TENANT-KEY-001 — Critical: signing keys are not bound to a tenant.**

The private table stores key_id, secret, active and revoked_at, but no tenant_id. Both establish_tenant_context and verified_tenant_context look up an active key by key_id only. The HMAC payload includes a tenant ID, but the database does not check that the selected key is authorized for that tenant.

Therefore, any process that possesses a valid global/service HMAC key can construct a valid signed context for another tenant if it can invoke the SECURITY DEFINER function. The worker's configured tenant ID narrows normal code behavior, but it is not a database-enforced key boundary against a compromised process or misconfigured handler.

Existing tests prove that runtime roles cannot read the private key table; they do not prove that a key for tenant A is rejected for tenant B.

## Required remediation design — approval required

1. Add a tenant UUID binding to each key record, with a foreign key to the tenant registry and a fail-closed NOT VALID constraint for legacy rows.
2. Update both context-establishment and context-verification SQL functions to require key_id AND tenant_id to match.
3. Treat existing unbound keys as unusable. Re-provision a separate key per tenant/service identity; do not silently backfill one global key to every tenant.
4. Add an immutable key-to-tenant binding and preserve existing key revocation/rotation semantics.
5. Update worker credential provisioning so a worker's key is bound to the exact NEXORA_WORKER_TENANT_ID.
6. Add real PostgreSQL 16 tests: key A signs tenant A successfully; the same key/signature cannot establish or verify tenant B; revoked keys fail; changing a key's tenant binding is rejected; rotation remains tenant-local.
7. Update runbooks and staging evidence. Require independent Security and Database sign-off before accepting Stage 5 tenant isolation.

## Compatibility and operational impact

- The change invalidates all existing unbound context keys until they are explicitly provisioned for a tenant.
- PostgreSQL integration fixtures and API/outbox worker tests must create tenant rows before registering tenant-bound keys.
- Production key material must remain outside source control and chat; use per-tenant managed secrets/KMS custody.
- No live or multi-tenant worker deployment is approved until the new database invariant is verified.

## Acceptance

- This is a verified finding and remediation design, not an implemented migration.
- Do not claim tenant isolation is fully accepted while a shared key can authenticate arbitrary tenant IDs.
- The schema change is security-sensitive and must not be implemented without explicit owner approval.
- Stage 5 operational acceptance and Stage 6 remain open; 99% engineering acceptance is not established; Stage 7 remains blocked.


## Superseding status — 2026-12-15

The repository finding described above was remediated by PR #281, merged at 787e21216aee3a74344363414ba8f473cd96effa. Migration 0028 now binds keys to tenant UUIDs; migration 0030 prevents duplicate stored signing material; all six exact-head workflows passed. This 2026-12-14 document remains the historical discovery record, not the current implementation status. See TENANT_BOUND_KEY_REMEDIATION_2026-12-15.md for the merged evidence and the remaining production gates.
