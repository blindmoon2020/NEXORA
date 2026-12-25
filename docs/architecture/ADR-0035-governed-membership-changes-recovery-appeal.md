# ADR-0035: Governed Membership Changes, Recovery and Appeal

- Status: Implemented on PR #344 branch; pending exact-head CI and independent review
- Date: 2026-12-25
- Depends on: ADR-0033 and ADR-0034
- Scope: P2 identity lifecycle only

## Context

Migration 0034 establishes tenant-bound invitations, privileged invitation approval, suspension and terminal offboarding. It does not yet provide controlled role/scope changes, invitation cancellation, member recovery, appeal handling, or a governed process for replacing/reconstituting existing tenant administrators.

These capabilities must not be implemented as direct writes to `tenant_memberships`, nor by accepting caller-supplied scopes, roles, approval flags, or MFA claims.

## Decision

1. **Versioned role and scope changes**: select an active server-owned `tenant_role_policies` version; never accept arbitrary scopes from an API request. Persist the policy version on the immutable governed decision; the current membership row records the resulting role/scopes and increments its version. Require an expected membership version and compare-and-swap under row lock.
2. **Privileged changes**: all privilege increases, administrator grants, risk-approval grants, write-capable grants, and administrator recovery require two distinct active administrators (initiator != approver), fresh independently verified MFA for both actors, a server-computed immutable decision hash over canonical JSONB fields (tenant, subject, action, role, policy version, expected membership version, initiator, reason and correlation), bounded expiry, and one-time atomic approval consumption. No self-approval or caller-supplied Boolean approval.
3. **Invitation cancellation**: allow only a same-tenant authorized initiator or independently authorized administrator to cancel a pending invitation; lock the row, reject consumed/expired/revoked invitations, and append a reason-coded audit event in the same transaction. A canceled token must never be accepted.
4. **Recovery and appeal**: model requests as durable cases, not direct status changes. A member may submit an appeal/recovery request; a separate authorized reviewer records a decision. Reinstatement from suspension requires a governed approval and current policy re-evaluation. Terminal offboarding is not reversible through the appeal endpoint; any return requires a new invitation and a new identity decision.
5. **Existing administrator continuity**: bootstrap/reconstitution is a dedicated dual-control workflow. It must not bypass normal tenant context, MFA, audit, or tenant isolation. If fewer than two eligible administrators remain, the workflow fails closed and requires a separately authorized break-glass process; no break-glass authority is invented by this ADR.
6. **Audit and atomicity**: persist request hash, policy version, expected/new membership versions, correlation ID, signed tenant-context nonce/key ID, both actor identities, decision hash, timestamps and reason code. Audit is append-only. State change, session revocation where required, approval consumption and audit commit in one transaction.
7. **Session and concurrency safety**: serialize membership changes with verified-session registration; use row locks and expected versions; reject stale requests, cross-tenant references, duplicate/replayed approvals and expired evidence.

## API boundary

The API exposes narrow POST actions only. It rejects unknown fields, duplicate JSON keys, arbitrary role/scope arrays, cookies, query-string ambiguity, oversized bodies and missing idempotency keys where creation is retryable. Authentication and recent MFA are verified from the signed OIDC token at the trusted service boundary; database functions independently verify signed tenant context and persisted membership scopes.

## Required tests before merge

- PostgreSQL 16 migration from a clean database and upgrade from the current main schema.
- Role/scope policy derivation, immutable policy versions, least-privilege defaults and prohibited arbitrary scopes.
- Same-tenant and cross-tenant cancellation, recovery and appeal.
- Initiator/approver separation; two independent fresh-MFA sessions; stale/missing MFA rejection.
- Server-computed decision-hash/action/tenant/subject/policy binding; verify stored digest recomputation, initiator remains an active administrator at approval, approval replay and expiry rejection.
- Concurrent role changes and approval consumption; stale membership version conflict.
- Suspension recovery revokes or preserves sessions only according to explicit policy; no stale session after a denied or rolled-back transition.
- Last-admin protection, two-admin continuity, and fail-closed behavior when dual control is unavailable.
- Crash, rollback, disconnect/reconnect, audit immutability and idempotent retry.
- API contract, authorization, rate-limit and security regression tests.

## Non-goals and gates

No production IdP provisioning, legal interpretation, global emergency authority, live trading, or production-readiness claim is made. P2 remains open until the complete lifecycle, independent security review, operational drills, retention policy and legal/regulatory review are evidenced. No workflow may silently lower MFA age, approval count, policy scope or evidence requirements.
