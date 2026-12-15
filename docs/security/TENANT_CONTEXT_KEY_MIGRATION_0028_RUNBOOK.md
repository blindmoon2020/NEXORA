# Tenant Context Key Migration 0028 Runbook

**Scope:** TENANT-KEY-001 / TENANT-KEY-002 remediation  
**Applies to:** PostgreSQL 16+ NEXORA environments  
**Execution mode:** controlled maintenance window; operator approval required  
**Never run against a customer or production database without a verified backup and approved change ticket.**

## Security invariant

Every context-signing key is bound to exactly one tenant UUID. The database checks both key_id and tenant_id when verifying write and read-only assertions. The (key_id, tenant_id) pair is unique; both fields are immutable after insertion. Migration 0030 additionally enforces uniqueness of the stored per-tenant signing-key bytes. A key identifier or secret from Tenant A must not authorize Tenant B.

## Pre-deployment checklist

1. Confirm a tested backup and restore point for the target database.
2. Inventory all rows in nexora_private.tenant_context_keys; identify active legacy keys and every service instance using them.
3. Pause authenticated application traffic and workers that establish tenant contexts. Do not allow old binaries to continue signing contexts during the schema transition.
4. Ensure the operator DSN uses TLS with sslmode=verify-full and least-privilege administrative access.
5. Generate a separate cryptographically random root secret of at least 32 bytes for every tenant in an approved secret manager. Never reuse one tenant's root secret for another tenant.

## Retire legacy unbound keys

For each legacy key_id, invoke the controlled provisioner with:

- NEXORA_TENANT_CONTEXT_KEY_OPERATION=revoke-legacy
- NEXORA_TENANT_CONTEXT_KEY_ID=<legacy-key-id>
- NEXORA_TENANT_CONTEXT_PROVISIONING_DSN=<verified TLS DSN>

The operation marks the legacy key inactive and sets revoked_at. It does not print or export key material. It refuses to run after migration 0028 has added tenant binding; use the tenant-scoped `revoke` operation after that migration. The migration refuses to continue while any legacy key remains active or has no revocation timestamp.

## Apply migration 0028

Apply migrations `0028_tenant_bound_context_keys.sql` and `0030_unique_tenant_context_key_material.sql` through the checksum migration runner. Migration 0028:

1. Creates an append-only retirement evidence table.
2. Stores only the SHA-256 digest and retirement metadata for revoked legacy keys.
3. Deletes the legacy secret rows; it does not guess or assign an old shared key to a tenant.
4. Adds the tenant UUID binding, composite primary key, tenant foreign key and immutable identity trigger.
5. Patches both context verification paths to require exact tenant binding.

Migration 0030 adds a fail-closed preflight and unique index over the digest of stored signing material, preventing identical per-tenant signing keys from being registered more than once. If either preflight fails, stop. Do not bypass a preflight or manually assign old keys to tenants. Reconcile legacy IDs, rotate/provision unique tenant keys, and retry after review.

## Provision independent tenant keys

For each tenant, generate a unique key ID and secret in the secret manager, then run the provisioner with:

- NEXORA_TENANT_CONTEXT_KEY_OPERATION=provision
- NEXORA_TENANT_CONTEXT_TENANT_ID=<tenant UUID>
- NEXORA_TENANT_CONTEXT_KEY_ID=<new unique key ID>
- NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX=<secret-manager injected hex>
- NEXORA_TENANT_CONTEXT_PROVISIONING_DSN=<verified TLS DSN>

The provisioner requires at least 32 root-secret bytes and refuses duplicate (key_id, tenant_id) pairs. It stores `SHA-256(root_secret || UTF-8 canonical tenant UUID)`, matching the derivation used by API, PostgreSQL, Outbox and Restore services. Configure each service instance with the same per-tenant root secret (not the derived database bytes) and its authorized key ID/tenant ID. The derived signing material is tenant-specific; do not reuse root secrets across tenants. Do not put secrets in GitHub, source files, command history, CI variables visible to users, logs, or chat.

## Post-migration verification

Run the PostgreSQL 16 integration suite and verify:

- Tenant A's key establishes A's context.
- Tenant A's key cannot establish B's context.
- Key ID and tenant binding cannot be changed.
- Revoked keys are rejected.
- Read-only assertion verification enforces the same tenant match.
- Rotation is tenant-local and old keys remain revoked.
- Retirement ledger contains only key hashes and immutable retirement metadata.
- RLS and runtime-role least privilege remain intact.

Resume services only after exact-head CI is green, tenant-specific key material is provisioned, service configuration is checked, and the change owner records operational approval.

## Current repository evidence boundary

This runbook and automated tests do not mean a production or Staging database has been migrated. No customer database, live credential, or production secret was accessed or changed by the code changes in this PR. Production/Staging migration, secret-manager provisioning, application rollout, and post-deployment verification remain separate operator activities.
