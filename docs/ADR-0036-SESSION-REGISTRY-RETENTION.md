# ADR-0036 — Fail-Closed Tenant Session Registry Retention

- **Status:** Proposed implementation; PostgreSQL 16 acceptance pending
- **Date:** 2026-12-25
- **Scope:** Private verified OIDC session registry only

## Context

Migration 0033 stores only hashed token identifiers, issuer, tenant, verified subject and expiry in `nexora_private.verified_token_sessions`. It previously had no controlled cleanup path. Retention duration is jurisdiction- and contract-dependent; engineering must not invent a legal retention period.

## Decision

Migration 0036 adds an append-only, per-tenant, versioned retention policy ledger. There is deliberately **no default or active policy**. Cleanup fails closed until an independently approved policy row exists and contains:
- a monotonically increasing policy version;
- an explicit `retention_after_expiry_seconds` value (including zero only if explicitly approved);
- an approver identifier and a SHA-256 digest referring to the external approval evidence;
- a SHA-256 digest referring to the external approval evidence; and
- an approval timestamp that is not in the future.

Policy rows are immutable. A later disabled policy version suspends cleanup; the latest version is authoritative. The database does not claim to validate the legal sufficiency of the external evidence. A privileged governance process must provision the row only after qualified legal/compliance and Security review.

The only cleanup function:
- is callable only by `nexora_operations_runtime`;
- requires a signed tenant context and `identity:session:cleanup` scope;
- works within exactly one tenant and a bounded batch of 1–1000;
- deletes only `verified_token_sessions` whose JWT expiry is older than the approved retention cutoff;
- uses row locks with `SKIP LOCKED` for concurrent workers; and
- writes an append-only cleanup audit record with policy version, cutoff, batch size, deletion count and signed-context reference.

It does **not** delete `tenant_revoked_tokens`, membership lifecycle audit, invitation records, or any other security/compliance evidence. No scheduled cleanup job is enabled by this ADR.

## Consequences

- Missing, disabled, future-dated or malformed policy fails closed; the operations role cannot read or provision policy rows.
- The API/runtime roles have no direct access to the private session registry, policy ledger or cleanup audit.
- Operations receives only function execution; it cannot select/delete registry rows directly.
- A policy's actual duration remains unconfigured until the accountable external approval exists.
- Session cleanup implementation does not satisfy the remaining live IdP/JWKS, production secret custody, operational drill, global emergency revocation, independent Security or legal acceptance gates.

## Verification required

- Clean migration chain through 0036 on PostgreSQL 16.
- Default-no-policy denial with no deletion.
- Approved policy cutoff behavior and bounded batch progression.
- Disabled latest policy and denial of policy insertion by the operations role.
- Non-superuser operations login, signed tenant context, cross-tenant denial.
- Function-only ACLs and append-only policy/cleanup evidence.
- Concurrent `SKIP LOCKED` cleanup and rollback/retry behavior.
- Exact-head CI and post-merge main CI.

**Production status remains BLOCKED until independent Security and qualified legal/compliance review approve the applicable retention policy and all other P2 gates.**
