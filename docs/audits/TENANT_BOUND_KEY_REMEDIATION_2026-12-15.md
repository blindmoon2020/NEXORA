# Tenant-Bound Context Key Remediation — 2026-12-15

## Scope and evidence

This report records the remediation of the tenant-context HMAC key reuse finding on PR #281. It supersedes the earlier assumption that the tenant binding column itself was missing.

The current `main` already contains migration `0028_tenant_bound_context_keys.sql`, which binds key rows to `(key_id, tenant_id)` and makes the verifier resolve a key using both identifiers. Do not add a duplicate tenant_id migration.

## Finding

Migration `0030_unique_tenant_context_key_material.sql` adds a fail-closed preflight for duplicate HMAC secret material and a unique index over `public.digest(secret, 'sha256')`. This prevents the same secret bytes from being registered for multiple tenant rows. Existing duplicate material requires controlled per-tenant rotation/re-provisioning before the migration can complete.

## Application and test changes

- API rate-limit store derives a tenant-scoped signing key from the injected root key and the canonical tenant UUID.
- Authenticated PostgreSQL tenant transactions use the same derivation rule.
- Outbox tenant context uses the same derivation rule for the tenant selected by the transaction.
- PostgreSQL API Rate Limit and Outbox fixtures provision distinct test key bytes per tenant using the equivalent SHA-256 derivation.
- API assertion tests derive the tenant-specific key rather than signing with the shared root key.
- Existing negative tests cover cross-tenant write-context forgery, read-only assertion forgery and duplicate key-material rejection.

Derivation is currently implemented as SHA-256(root-key bytes concatenated with UTF-8 canonical tenant UUID). This is a compatibility bridge for the injected root secret and is not a replacement for production KMS/HSM custody, key rotation, versioned derivation, or an independent cryptographic review. Production multi-tenant deployment remains blocked pending those controls and independent approval.

## Exact-head CI status

PR: [#281](https://github.com/blindmoon2020/NEXORA/pull/281)  
Branch: `security/tenant-bound-key-isolation-2026-12-14`  
Commit under validation: `b1c274c811b01f92264e21929f74333e5c51d4b5`

At report preparation, GitHub Actions had started the exact-head workflows. NEXORA CI, Security Checks, PostgreSQL Integration, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT were still in progress. No passing result is claimed here. Recheck the exact head before any merge decision.

## Merge and deployment decision

- PR #281 is not merged.
- PR #265 remains stale/diverged and must not be merged as-is.
- Do not activate multi-tenant production workers or live execution based solely on this repository change.
- Keep paper-only execution.
- Require all mandatory exact-head CI checks to pass, plus independent Security/Database review and production key-custody/rotation approval.
