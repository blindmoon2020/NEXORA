# Priority 7 — Kill Switch & Human Approval

**Status:** implementation hardening in progress on `phase7/postgres-kill-switch-order-interlock`.  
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

## Remaining Priority 7 work

- Integrate the risk-gated approval workflow, PostgreSQL paper order store and durable kill switch behind one application service; the current `PaperExecutionWorkflow` still uses `SQLitePaperLedger`.
- Add dual-control and approval revocation/replacement semantics, approval policy versioning and explicit approver authority validation.
- Test concurrent halt vs order admission and stale-generation races across independent PostgreSQL connections.
- Ensure all execution entry points (including future API/mobile paths) call the same interlock; database direct function grants remain least-privilege.
- Independent Security/Risk review of the approval trust boundary and deployed runtime identity.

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


## Execution-path audit follow-up — PR #144

- The current WSGI dispatcher exposes health, session introspection, market-data reads and portfolio reads only. It rejects non-GET methods and returns 404 for unknown GET routes. No order/trading endpoint is present.
- The PostgreSQL workflow requires PostgreSQL order/approval/operations stores sharing the same tenant database. It does not accept a SQLite ledger.
- The legacy SQLite workflow constructor now fails closed unless `legacy_mode=True` is explicitly supplied. This is a compatibility isolation guard, not deletion of the legacy module.
- New independent regression tests cover absence of common order/execution API paths, POST rejection, health live-execution flag and SQLite-ledger rejection by PostgreSQL workflow composition.
- Detailed scope, threat/control matrix and remaining acceptance gates: [Priority 7 Execution Path Audit](PRIORITY7_EXECUTION_PATH_AUDIT_2026-12-09.md).
- PR #144 exact-head NEXORA CI: 839 passed / 81 skipped; PostgreSQL 16, PostgreSQL integration, Security Checks and OIDC/JWT passed; Browser E2E was pending at the time of this update.
- Priority 7 remains open pending full exact-head checks, deployment/composition and worker entry-point audit, deployed gateway probes, and independent Security/Risk review.


### PR #144 final verification

PR #144 merged at `8c465966e7bf69af1c2a6a055a561088f436db8e`. All six exact-head workflows passed (NEXORA CI 839 passed / 81 skipped; PostgreSQL 16, PostgreSQL integration, Security Checks, Browser E2E and OIDC/JWT green). Post-merge main CI, Security and OIDC workflows also passed. Priority 7 remains open: repository-wide deployment/worker composition enumeration and independent Security/Risk sign-off are not complete.
