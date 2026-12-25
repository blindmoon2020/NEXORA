# ADR-0034: Governed tenant membership lifecycle

**Status:** Implementation in progress in PR #343; exact-head CI and independent review pending  
**Date:** 2026-12-23  
**Owners:** NEXORA Product, Security and Compliance  
**Related:** Issue #337, ADR-0033, migration 0033, `docs/STAGE6_PRIORITY2_IDENTITY_AUTH_AUDIT.md`

## Context

NEXORA now resolves membership in a signed tenant context and registers verified token sessions against the tenant. PR #341 adds tenant-scoped revocation with database-enforced actor/target binding. However, the current API is read-only: there is no governed invitation, provisioning, role/scope administration, suspension, offboarding, recovery, appeal or session-revocation route.

The existing `tenant_memberships` relation and read adapter are not a complete lifecycle. Direct database writes or arbitrary caller-supplied role/scope values are not an acceptable administration process.

## Decision proposal

### 1. Tenant authority boundary

- Every operation is bound to exactly one tenant, target subject, membership version, action, request correlation UUID and signed actor context.
- A tenant administrator may administer only members and sessions in that same tenant.
- Tenant APIs must never create global revocations or change memberships in another tenant.
- Global compromised-credential invalidation is a separate security-authority workflow. It requires an explicitly named authority, independent dual control, emergency audit and separate tests; it is not part of this ADR.

### 2. Lifecycle state machine

The implementation must define and enforce a versioned state machine, rather than allowing arbitrary status writes:

`INVITED -> ACTIVE -> SUSPENDED -> ACTIVE` (only after approved reinstatement)  
`ACTIVE -> DISABLED` (offboarding / terminal deprovisioning)  
`INVITED -> EXPIRED` (invitation TTL elapsed)

- Suspended and disabled memberships deny authentication immediately.
- Disabled is terminal for the existing membership identity. Re-onboarding requires a new governed provisioning decision, not an in-place status flip.
- Recovery and appeal create a reviewed decision; they do not themselves restore access.
- Exact transition rules, actor eligibility and reasons must be enforced by database routines and the service, not by UI convention.

### 3. Invitation and provisioning

- Invitation tokens are generated with cryptographically secure randomness, stored only as a one-way digest, bound to tenant, intended recipient/subject, invitation version and expiry, and consumed once.
- Expired, replayed, revoked or cross-tenant invitation tokens fail closed.
- The initial implementation must not send real email or create external IdP identities. It may expose a provider-neutral delivery contract and test sink only until an approved provider and operational process exist.
- Repeated requests with the same tenant/initiator-scoped idempotency key and canonical request digest return the prior invitation ID without duplicating audit effects. The raw invitation token is disclosed only on the first successful response; replay responses never disclose it again.
- Invitation creation requires a tenant- and initiator-scoped `Idempotency-Key`; only its SHA-256 digest and a canonical request digest are stored. Concurrent retries serialize and return the prior invitation ID without duplicating audit effects. The raw invitation token is disclosed only on the first successful response; a replay never re-discloses it.
- Expired invitations transition to `expired` only inside the next governed create operation and emit an append-only `invitation_expired` audit event before a replacement invitation is created.

### 4. Roles and scopes

- Role definitions and role-to-scope mappings are versioned, server-owned policy data.
- Clients cannot submit arbitrary scopes. The service derives effective scopes from an approved role policy and records the policy version/digest.
- Unknown roles, scopes, policy versions or stale membership versions fail closed.
- Privileged role grants (including tenant_admin and risk authority) require two distinct people: initiator != approver. Approval is bound to tenant, target, requested role, policy digest, reason and request correlation; it requires recent MFA and one-time atomic consumption.
- A tenant admin cannot approve their own request or grant themselves a higher role.

### 5. Suspension, offboarding and session invalidation

- Each administrative write re-verifies the bearer token and registers/checks the actor session in the same transaction as the action. This serializes the action against concurrent revocation.
- Suspension/offboarding and tenant-scoped session invalidation execute in one PostgreSQL transaction.
- The transaction locks the membership and relevant registered sessions, validates expected membership version, changes membership state, writes immutable audit evidence and appends revocation rows for sessions belonging to that tenant/subject.
- Concurrent authenticate/register versus suspend/offboard races must serialize so no newly registered session survives a committed suspension.
- Other tenant memberships for the same subject remain unchanged unless an independently authorized action targets them.
- No tenant lifecycle action may delete or rewrite historical revocation/audit evidence.

### 6. MFA and sensitive actions

- The trusted API derives MFA freshness only from cryptographically verified OIDC claims (the verifier currently recognizes `amr` containing `mfa` and a valid `auth_time`) and applies the existing `require_step_up` contract.
- Client headers, request JSON, unverified claims and caller-supplied timestamps are never MFA evidence.
- The signed database context marker `identity:session:revoke:mfa` is added only after the trusted service validates recent MFA for the exact action.
- The current API is read-only. No sensitive route is considered implemented until route-level tests prove the full token -> membership -> recent MFA -> action scope -> transaction -> audit path.

### 7. Audit and concurrency

Each transition must persist immutable evidence containing at least:
- tenant, actor, target subject and action;
- prior/new state and membership version;
- reason code, request correlation UUID and decision/approval evidence digest;
- signed context nonce and key ID;
- policy version/digest and trusted timestamps.

Use database constraints, row locks, optimistic version checks and idempotency keys. Runtime roles receive function-only access to private lifecycle state. Direct table mutation must be denied. Audit evidence must be append-only and tamper-evident under the documented database trust boundary; do not claim protection against a privileged DBA without independent off-host anchoring.

### 8. Retention and deletion

- Do not invent a retention period. It requires an accountable legal/compliance owner and jurisdiction-specific review.
- Expired invitation/session-registry cleanup may be implemented only after a versioned retention policy defines eligibility, audit evidence and recovery behavior.
- Append-only revocation and material decision audit records are not deleted by routine cleanup.
- Any data-subject erasure or legal hold workflow requires a separate approved data-classification and records policy.

## Implementation sequence

1. Add lifecycle schema and transition functions with least-privilege ACLs.
2. Add provider-neutral service contracts and API request/response schemas; keep real external delivery disabled.
3. Add dual-control approval binding for privileged grants and reinstatement, reusing the existing approval evidence mechanism only after verifying initiator/approver separation and atomic one-time consumption.
4. Add routes with authentication, tenant binding, trusted recent-MFA and request correlation.
5. Add PostgreSQL 16 tests for every state transition, role escalation, invitation replay/expiry, tenant crossing, stale version, concurrent suspend/register, approval replay, rollback, DB disconnect, audit immutability and idempotency.
6. Add independent Security review and operational offboarding/recovery drills. Legal/compliance obligations remain separately approved.

## Acceptance criteria

- No cross-tenant read or write, including concurrent races.
- No self-approval or single-actor privileged role grant.
- No client-controlled role/scope assignment.
- Suspension/offboarding denies access immediately and atomically invalidates only the affected tenant sessions.
- All actions are idempotent, version-checked and auditable.
- Missing/stale MFA, approval, membership, policy or database state fails closed.
- PostgreSQL 16 integration and regression suites pass on the exact PR head.
- Independent Security, operational and legal/compliance sign-offs are separately recorded before production use.

## Explicit non-goals

This ADR does not authorize production IdP provisioning, KYC/KYB/AML screening, sanctions/PEP decisions, email delivery, customer onboarding, global emergency revocation, live trading or any paid service activation.
