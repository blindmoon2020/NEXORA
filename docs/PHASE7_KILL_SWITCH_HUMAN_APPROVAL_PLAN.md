# Priority 7 — Kill Switch & Human Approval

**Status:** PostgreSQL approval backend and workflow service merged in PR #142; Priority 7 remains in progress pending application composition and independent review.  
**Execution mode:** paper-only. No broker/live execution is authorized.

## Existing foundations verified

- `security/approval.py` validates tenant, initiator, approver separation, action scope, decision SHA-256, issue/expiry timestamps, recent MFA, signature verification and one-time nonce consumption.
- `security/signing.py` defines a managed KMS/HSM signer contract; it explicitly forbids home-grown production cryptography and local production fallback.
- `operations/resilience.py` defines typed halt reasons, fail-closed kill-switch behavior, generation-based compare-and-set, independent clearance digest for resume and durable recovery-evidence contracts.
- `operations/postgres.py` persists tenant-scoped kill-switch state through authenticated PostgreSQL transactions, checks action scopes, and requires independent clearance evidence on resume.
- Migration 0010 adds database-level monotonic-generation and clearance guards for kill-switch transitions.
- `PostgresPaperOrderStore` atomically consumes a one-time MFA-backed approval and creates a paper order in one PostgreSQL transaction.

## Critical gap found and patched on this branch

The PostgreSQL paper-order store previously consumed approval and created a paper order without checking the durable tenant kill-switch state. The higher-level `PaperExecutionWorkflow` did check a kill-switch protocol, but that workflow uses `SQLitePaperLedger`; the PostgreSQL order-store path was not protected by the same interlock.

Changes on this branch:
1. Add a `SELECT ... FOR SHARE` on `nexora.tenant_control_state` inside the same authenticated tenant transaction before approval consumption and order insertion.
2. Reject a halted tenant with `ExecutionHalted`.
3. Fail closed if the durable control-state row is missing.
4. Preserve idempotent retries for an already-created order even if the tenant is subsequently halted; no new order is created by the retry.
5. Seed explicit initial control-state rows in PostgreSQL paper-order integration fixtures.
6. Add real PostgreSQL tests for active halt rejection, missing-state fail-closed behavior, no approval consumption on rejection, and idempotent retry after halt.
7. Extend Phase 11 runtime-role tests so `outbox_audit` is included in append-only DELETE-denial coverage.

## Implemented in PR #142

- Added `PostgresApprovalStore` for tenant-scoped signed approval issuance and one-time revocation. It delegates signature validation to the existing `ApprovalSignatureVerifier`; no signature format, algorithm, trust root or KMS/HSM behavior was changed.
- Added migration 0016 with evidence digest binding and revocation metadata. Approval evidence binds tenant, approval ID, initiator, approver, nonce hash, decision hash, action scope, MFA timestamp, issue time and expiry.
- Issuance requires an active tenant `risk_officer` or `tenant_admin` approver membership, plus a separate authenticated initiator and the `paper_approval:issue` scope.
- PostgreSQL order admission re-verifies the signed evidence and compares it with the stored evidence digest and all critical identity/timestamp fields. Approval consumption and order insertion remain atomic under the same transaction and durable kill-switch lock.
- Unsigned approval-row admission is disabled by default. Legacy unsigned behavior requires explicit `allow_legacy_unsigned_approval_rows=True`, used only by legacy test fixtures.
- Added `PostgresPaperExecutionWorkflow` for risk-gated paper orders, PostgreSQL approval/order stores, trusted instrument resolution and the durable PostgreSQL kill switch. The existing `PaperExecutionWorkflow` remains the SQLite legacy implementation.
- Revocation is one-time, cannot alter consumed approvals, and writes immutable audit evidence. Tests cover expired approvals, unauthorized approvers, nonce replay, revocation rejection and independent-connection revocation-vs-consumption race.
- PR #142 exact-head six workflows passed: NEXORA CI (834 passed, 81 skipped), PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT. PR #142 is merged.

## Remaining Priority 7 work

- The current WSGI API intentionally exposes no trading routes. Do not add order submission routes without a separate reviewed API/security design. When an execution application boundary is approved, compose `PostgresPaperExecutionWorkflow` there and ensure every future API/mobile/worker entry point uses it.
- Retire or strictly isolate the SQLite `PaperExecutionWorkflow` so it cannot become a production execution fallback. No production route is currently wired to either workflow.
- Add broader independent-connection tests for all approval/kill-switch entry points, including revocation, consumption, expiry boundaries, duplicate/conflicting idempotency and rollback under connection loss.
- Add approval policy versioning and replacement semantics if the product policy requires them; never mutate or silently reissue signed evidence.
- Complete independent Security/Risk review of the approval trust boundary, runtime identity and deployed RLS/grants.
- Priority 8 still owns KMS/HSM deployment, managed key lifecycle, secret rotation, TLS, backup/restore, measured RPO/RTO, worker supervision, observability and penetration testing.

## External blockers

- Production KMS/HSM provider, tenant IAM policy, non-exportable key configuration, rotation and revocation propagation.
- Staging verification with actual identity provider, runtime grants and non-owner NOBYPASSRLS role.
- Independent security review and penetration testing.

No broker adapter or live trading path is enabled.


## 8. Merged PostgreSQL order-admission interlock — PR #127

- Merge commit: `4689a401a36b9ae793a5ec906fcbc4f35646b501`.
- Exact tested head: `644d3c836d70d204f03058444d1c38487e45d4f6`.
- NEXORA CI: **833 passed, 58 skipped**.
- All six required workflows succeeded: NEXORA CI, PostgreSQL Integration, PostgreSQL 16 Integration, Security Checks, Browser E2E and OIDC/JWT.
- `PostgresPaperOrderStore.create_approved_order` now requires an existing unhalted tenant control row locked `FOR SHARE` before consuming a new approval or inserting a new order. Missing or active state fails closed.
- Idempotent retry for an already-created order remains read-only and succeeds after halt; it cannot create a new order.
- PostgreSQL tests cover active halt, missing state, approval non-consumption on rejection and idempotent retry after halt.

The full application workflow remains to be unified: `PaperExecutionWorkflow` still uses `SQLitePaperLedger`, while the PostgreSQL order store is a separate adapter. Concurrent halt/order race tests, dual-control and approval revocation semantics remain open.


## Verified concurrency evidence — 2026-12-09

PR #140 merged after all six exact-head workflows passed. The PostgreSQL integration command displayed 70 passing dots. Added tests use independent PostgreSQL connections and cover:

1. Two writers racing the same tenant control-state generation; exactly one compare-and-set succeeds.
2. Durable halt activation racing order admission; after halt commits, a fresh approval cannot create an order and remains unconsumed.
3. Two order creations racing to consume the same approval ID; exactly one order is created.

This closes the Priority 7 concurrency-test gate only. It does not complete Priority 7. The high-level workflow still uses SQLite, and the PostgreSQL approval-issuance/signed-evidence binding path is not yet implemented.


## PR #142 merged implementation record — 2026-12-09

- Merge commit: `2ebbde3f8bfb91c3620a7623a0894df92bc09c87`.
- Tested PR head: `9c86206e6f53f81efbbfd34d72299feddc9df971`.
- All six exact-head workflows passed. PostgreSQL 16.16 integration and full PostgreSQL integration passed.
- Full unit suite: 834 passed, 81 skipped.
- No live-trading, broker-dispatch, trust-root, signature-format, algorithm or KMS/HSM changes were introduced.
