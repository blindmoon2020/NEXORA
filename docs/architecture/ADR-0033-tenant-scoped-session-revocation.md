# ADR-0033: Tenant-scoped verified-session revocation

**Status:** Implemented in an isolated branch; awaiting PostgreSQL 16 and full CI acceptance  
**Date:** 2026-12-23  
**Related:** Issue #337, migration 0033

## Context

The prior revocation ledger was globally keyed by issuer and token digest. Its write function checked a signed identity:session:revoke context but did not prove that the target token belonged to the actor's tenant or identify the target subject. An administrator in one tenant could therefore attempt to revoke a token identifier without a database-verifiable tenant/subject relationship.

## Decision

1. Tenant-scoped revocation is the only administrative revocation path.
2. Authentication verifies the token cryptographically, resolves an active membership for the requested tenant, then registers the verified session in a server-controlled PostgreSQL registry.
3. The registry key is issuer + SHA-256 token identifier + tenant. It binds the digest to the verified subject and expiry. Raw JWTs and raw token identifiers are not stored.
4. Revocation derives tenant and actor from the transaction-bound signed database context. The target subject and expiry are derived from the registry; callers cannot supply or override them.
5. The database requires an active tenant_admin membership with the persisted identity:session:revoke scope and a previously registered target session in the same tenant.
6. Session registration and revocation serialize on the same registry row. A revocation attempt for a session registered only in another tenant is rejected.
7. Existing global revocation rows remain global deny entries for backward safety. No tenant API can create a global revocation. A future compromised-credential/global-security workflow requires a separate privileged authority, dual control, audit design and explicit approval; it is not exposed by this change.
8. Revocation evidence is append-only and stores the signed transaction context nonce and key ID as its correlation/evidence reference. Runtime roles receive function execution only, not direct table access.

## Authentication order

Cryptographic JWT verification → active tenant membership → signed tenant session registration + global/tenant revocation check → authenticated principal.

This order prevents an untrusted caller from selecting an arbitrary tenant to register or revoke a token. Missing membership, invalid context, database failure or ambiguous registry identity fails closed.

## Concurrency and replay

The registration upsert and revocation SELECT FOR UPDATE contend on the same (issuer, digest, tenant) row. Revocation requires an existing registered session and is idempotent through a tenant-scoped primary key. Repeated authentication does not erase revocation evidence; the registry function returns the revoked state.

## Boundaries and open work

- Migration 0033 adds the verified-session registry and tenant-scoped append-only revocation ledger.
- PostgreSQL 16 integration tests must prove cross-tenant denial, same-tenant success, idempotency, concurrency, immutable evidence and least-privilege ACLs.
- This is not a production IdP/JWKS certification or a complete membership lifecycle.
- Invitation/provisioning, role/scope changes, suspension/offboarding, recovery and appeal remain separate work.
- Global emergency revocation, expired-session retention/cleanup, production key custody, live IdP/JWKS and independent Security review remain blocked/not measured.
- No KYC/AML, retention duration or jurisdictional legal rule is inferred by engineering.

## Consequences

Tenant A cannot revoke a session that is registered only in tenant B. A single issuer/token identifier can be registered separately for multiple tenant memberships, and revoking one tenant session does not silently revoke another. Compromised-credential global invalidation remains a separate security authority and cannot be performed through the tenant administrator function.
