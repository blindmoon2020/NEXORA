# ADR-2026-12-23-02 — Identity Administration and Consent Contract

- **Status:** Proposed; implementation may proceed behind internal service boundaries, but no production administration route is authorized.
- **Date:** 2026-12-23
- **Scope:** Tenant membership lifecycle, dual-control approval, token-revocation boundary, consent event history and audit evidence.
- **Related:** Issue #337; migration 0026; PR #336.

## Context

NEXORA has a PostgreSQL-backed tenant membership read adapter and an issuer/JWT-ID-digest revocation ledger. Membership reads use a signed tenant transaction context and the least-privilege `nexora_api_runtime` role. Revocation evidence is append-only and accessed through narrow `SECURITY DEFINER` functions.

The current token-revocation key is global per `(issuer, token_id_sha256)`; it does not record target subject or revoking tenant. The database function checks a signed `identity:session:revoke` scope but does not prove that the target token belongs to a member of the actor's tenant. The current API has no membership-administration routes.

The existing `nexora.human_approvals` / `PostgresApprovalStore` is paper-order-specific: its signed approval contract binds a portfolio and instrument. It must not be reused for identity administration.

## Decisions

### 1. Revocation boundary

1. **Tenant suspension is tenant-scoped.** Disabling a membership must cause the next authentication/authorization check for that tenant to fail because membership is re-resolved from PostgreSQL. It must not implicitly revoke a JWT that may also be used for other tenant memberships.
2. **Global token revocation is reserved for credential compromise / global security response.** This membership workflow never grants the global `identity:session:revoke` scope, and no tenant administration route may expose the existing revocation primitive. However, the legacy database function still accepts a signed tenant context carrying that scope; any pre-existing/manual assignment is therefore a known security blocker. Before production, inventory and remove legacy tenant grants of `identity:session:revoke`, then implement a separate system-level security authority and target-session registry and independently review it.
3. **No silent policy inference.** Any future tenant-specific session revocation must resolve a server-side session registry mapping token digest to subject and tenant memberships. Client-supplied JWT IDs, subjects or tenant identifiers are not sufficient evidence.

### 2. Membership lifecycle

1. Administration operates on an already verified external subject identifier. No invitation by email, identity proofing or external IdP account creation is included in this contract.
2. Membership status changes are tenant-bound and audited. Suspension is a narrowly scoped emergency action requiring `identity:membership:suspend` and recent MFA; it disables only the target tenant membership.
3. Provisioning, reactivation, role changes and scope changes require a pending change request and a second independent approver. The initiator, approver and target subject must be distinct.
4. Grants of `tenant_admin` or `risk_officer` require the stronger `identity:membership:approve_privileged` scope and recent MFA by the independent approver.
5. The exact decision digest binds tenant, target subject, action, current membership state, requested role/scopes/status, reason code, evidence reference, initiator and idempotency key. Request expiry is stored and enforced separately; an idempotent retry returns the original persisted expiry. A changed decision requires a new approval.
6. All write operations use narrow PostgreSQL functions with signed tenant-context and scope checks. Each function rechecks the actor's current active membership and stored scopes in PostgreSQL; approval also rechecks that the initiator remains active and authorized at apply time. Runtime roles receive no direct INSERT/UPDATE/DELETE/TRUNCATE access to identity administration or audit tables.
7. Approval nonce consumption and membership mutation occur in the same PostgreSQL transaction. A rollback must not consume the approval nonce or leave partial membership/audit state.

### 3. Identity-specific approval evidence

1. Reuse the provider-neutral `ApprovalEvidence` contract and `authorize_sensitive_action` validation semantics where appropriate.
2. Do **not** reuse the paper-order `human_approvals` table or `PostgresApprovalStore`.
3. Implement a separate identity approval record/replay store that binds tenant, target, action, decision digest, initiator, approver, MFA timestamp, expiry, nonce and evidence hash.
4. The approver must be different from the initiator and target. Nonces are tenant-scoped, one-time and consumed atomically with the action.
5. Signature verification is provider-neutral. Tests may use ephemeral test keys; production signing keys must come from an approved secret manager/KMS. No production key or external service is activated by this ADR.

### 4. Consent event history

1. Consent is an immutable event stream, not a mutable Boolean. Each event binds subject, tenant, purpose, policy ID/version, locale, policy-text SHA-256, decision (`granted`, `denied`, `withdrawn`), actor, capture time, optional expiry, correlation ID and evidence reference.
2. The current state is derived from the latest valid event for the exact purpose and policy version. Missing, denied, withdrawn, expired or version-mismatched evidence fails closed.
3. Raw policy text and unnecessary personal data are not stored in the event table; the approved text is versioned separately and referenced by digest.
4. No legal basis, jurisdiction, consent requirement or retention period is inferred by engineering. A policy cannot be activated until its owner and Legal/Compliance approval are recorded.
5. Withdrawal records a new event. It does not erase the historic grant. No automatic data deletion is triggered by this ADR.

### 5. Audit and data protection

- Every request, approval, rejection, suspension and consent event is tenant-bound, correlated and append-only.
- Audit payloads contain the minimum required identifiers and hashes; never store raw JWTs, signing secrets or unnecessary PII.
- Cross-tenant reads/writes, missing/stale context, invalid signatures, missing scopes, stale MFA, expired approval, replayed nonce, database outage and ambiguous state fail closed.
- Audit immutability is enforced by database privileges and triggers; application-level append-only claims alone are insufficient. This is not protection against a privileged DBA/superuser. Off-host audit anchoring, separate administration and an independent witness remain production gates.

## Required PostgreSQL 16 acceptance tests

1. Same-tenant request, idempotent retry, conflicting idempotency key and version conflict.
2. Cross-tenant request/approval/suspension denial.
3. Initiator self-approval and target-as-approver denial.
4. Invalid signature, wrong decision digest, wrong action scope, stale/future MFA, expired approval and replayed nonce denial.
5. Concurrent approvals: exactly one transaction applies; duplicate approval cannot apply twice.
6. Fault injection before/after nonce insertion, membership update, audit insert and commit; rollback leaves no partial effect and permits valid retry.
7. Suspension requires step-up and only disables the target tenant membership; other tenant memberships remain unaffected.
8. No direct runtime DML/TRUNCATE on protected tables; append-only audit and consent events.
9. Consent grant/deny/withdraw/expiry/policy-version mismatch, cross-tenant isolation and fail-closed missing policy.
10. PostgreSQL restart/reconnect and worker replay do not duplicate membership changes or consent events.

## Explicit non-goals / blockers

- No production IdP/JWKS onboarding, invitations, customer identities or account provisioning.
- No KYC/KYB/UBO, AML, sanctions/PEP screening or regulatory compliance claim.
- No global session-revocation endpoint until a separate global-security authority and session registry are approved.
- No jurisdiction-specific legal basis, consent text, retention period or deletion workflow until Legal/Compliance approval.
- No production routes until independent Security review, operational offboarding drills and secret-manager/KMS evidence exist.
- No paid service, account, API token, external provider or customer data is activated.

## Implementation sequence

1. Add PostgreSQL migration for identity change requests, identity approval nonce/evidence and consent event ledger.
2. Add internal Python stores/services with strict input validation, signed tenant context, idempotency and fail-closed behavior.
3. Add independent unit tests and PostgreSQL 16 integration/concurrency/fault-injection tests.
4. Update identity audit, master roadmap, architecture records and changelog.
5. Open a PR; merge only after exact-head CI and diff review. Production acceptance remains blocked pending independent human/legal/security approvals.
