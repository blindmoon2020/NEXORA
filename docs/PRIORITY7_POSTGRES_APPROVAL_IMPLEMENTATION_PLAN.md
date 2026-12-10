# Priority 7 — PostgreSQL Approval and Workflow Implementation Plan

**Date:** 2026-12-09  
**Branch:** `priority7/postgres-approval-workflow`  
**Base:** current `main` at `4acfaaa7f3735e3899a6d331dc466207a0f13b5b`  
**Status:** source audit complete; implementation plan recorded; code acceptance not claimed.

## 1. Source files inspected

- `src/nexora/security/approval.py`
- `src/nexora/security/signing.py`
- `src/nexora/security/identity.py`
- `src/nexora/storage/postgres.py`
- `src/nexora/execution/workflow.py`
- `src/nexora/execution/postgres_store.py`
- `src/nexora/execution/sqlite_ledger.py`
- `tests/test_paper_execution_workflow.py`
- `tests/test_postgres_integration.py`
- `db/postgresql/0001_core.sql`
- Priority 7 audit, implementation plan and master roadmap.

## 2. Verified current design

1. `ApprovalEvidence` contains approval ID, tenant, approver, initiator, decision digest, action scope, reason, issue/expiry/MFA timestamps, nonce and signature.
2. `ApprovalSignatureVerifier` is the existing cryptographic boundary. It must remain the only authority for signature validity; no local cryptography or alternate signature format is to be introduced.
3. PostgreSQL `human_approvals` already persists tenant, approval ID, nonce hash, initiator, approver, decision hash, action scope, authentication strength, MFA time, expiry and consumption time. It enforces tenant-scoped nonce uniqueness and initiator/approver separation.
4. `PostgresPaperOrderStore.create_approved_order` locks the approval row and consumes it in the same transaction as order insertion, while locking durable kill-switch state. It currently does not bind the stored approver and nonce hash to the signed `ApprovalEvidence`.
5. `PaperExecutionWorkflow` currently depends directly on `SQLitePaperLedger` and `ApprovalReplayStore`; signature verification/replay consumption and order persistence are separate operations.
6. The PostgreSQL order store accepts portfolio and instrument UUIDs, while the current high-level workflow accepts only a symbol. The PostgreSQL application path therefore needs explicit, trusted portfolio/instrument resolution; it must not accept caller-supplied IDs without tenant-scoped ownership checks.
7. The existing PostgreSQL tests deliberately seed approval rows directly. Those fixtures prove transaction behavior but do not prove signed approval issuance. They must remain clearly identified as low-level store fixtures and must not be used as the application authorization path.

## 3. Required implementation sequence

### A. Approval evidence validation and issuance
- Add a PostgreSQL approval service/store using the existing `PostgresTenantDatabase` authenticated tenant transaction and RLS context.
- Validate all current `ApprovalEvidence` fields and call the injected existing `ApprovalSignatureVerifier` before persistence.
- Bind the persisted row to the signed evidence by comparing tenant, UUID approval ID, initiator, approver, SHA-256 nonce digest, decision digest, action scope, MFA timestamp and expiry.
- Add a deterministic evidence digest for audit/replay binding without changing the signed payload format.
- Add explicit revocation state and a tenant-scoped revocation operation; revoked approvals must never be consumed.
- Require dedicated authorization scopes for issue/revoke and separation of duties. Never trust a client-created database row as signed evidence.

### B. Atomic PostgreSQL order admission
- Extend the strict application admission path so evidence is re-verified and matched to the persisted approval row.
- In one PostgreSQL transaction: lock approval row; lock durable kill-switch row; verify approval is active, unexpired, unrevoked, unused and exactly bound to evidence; consume approval; insert paper order.
- Preserve idempotent retries without consuming a second approval or creating a second order.
- Any rejected order, missing state, failed authorization, expired/revoked approval or insert failure must leave approval unconsumed through transaction rollback.

### C. High-level paper workflow
- Add a PostgreSQL-backed application path for `PaperExecutionWorkflow`; the default execution path must not use `SQLitePaperLedger` or `SQLiteApprovalReplayStore`.
- Require trusted tenant-scoped portfolio/instrument resolution and use the existing Risk Gate and decision digest.
- Route order creation, lifecycle, fills, accounting and reconciliation through PostgreSQL services.
- Keep SQLite only as an explicitly isolated local/test adapter if compatibility tests still need it; it must never be a production fallback.
- Preserve paper-only execution mode. No broker dispatch or live mode.

## 4. Migration boundary

A new forward-only migration (next sequential version after the current migration set) is expected to add:
- evidence digest binding;
- approval revocation timestamp, actor and reason;
- constraints/indexes for valid revocation and active-approval lookup.

The migration runner's clean-install expected version list, checksum/drift tests, rollback notes and PostgreSQL integration fixtures must be updated. Existing approval rows must remain valid only under an explicit legacy policy; do not silently treat unsigned legacy rows as signed evidence in the new strict application path.

## 5. Independent test matrix

- Signature invalid, verifier exception, malformed evidence and tenant mismatch.
- Initiator/approver self-approval rejection.
- Approval ID, nonce hash, decision hash, scope, MFA timestamp and expiry mismatch.
- Issue duplicate approval ID and duplicate tenant nonce.
- Expiry, revocation, consumed approval and replay.
- Concurrent issue/revoke/consume with independent PostgreSQL connections.
- Two concurrent orders for one approval: exactly one order.
- Kill-switch halt/order race and missing control-state fail-closed.
- Rejected order and database insert failure leave approval unconsumed.
- Tenant RLS, runtime role (NOBYPASSRLS), append-only audit and least-privilege scopes.
- Workflow-level tests prove PostgreSQL is the configured persistence path and no SQLite replay/ledger is touched.
- Exact-head required CI workflows and PostgreSQL 16 integration must pass.

## 6. Explicit safety boundary

This implementation must not change:
- signature serialization/canonical format;
- cryptographic algorithm;
- trusted key material or trust roots;
- KMS/HSM provider behavior or key lifecycle policy.

If source-level constraints require any of these changes, stop and submit a separate design for explicit owner approval. Do not enable broker dispatch or live trading.

## 7. Acceptance rule

Priority 7 remains **IN PROGRESS** until code, migrations, tests, exact-head CI, post-merge CI, file-level audit and independent Security/Risk review are complete. A successful unit suite alone is insufficient. No engineering completion percentage is assigned by this plan.


## 8. Verification update — 2026-12-10

The implementation items in this plan have since been delivered across PRs #142, #148 and #151. PR #151 merged at `1f3f8be09d75b9d3f69e619fb5937258366bc005` (tested head `66ade2404b12fb2d8b3b6244776ce77304ef8033`). Exact-head NEXORA CI, PostgreSQL Integration, PostgreSQL 16 Integration, Security, Browser E2E and OIDC/JWT workflows passed; the PR Checks UI also showed Portfolio Optimizer successful. Post-merge main CI, Security and OIDC workflows passed.

PR #151 reuses the pre-existing authoritative human-approval immutability trigger rather than adding a redundant second trigger. Its PostgreSQL integration test asserts the actual P0001/`psycopg.errors.RaiseException`, explicitly rolls back the failed transaction, verifies same-key replay returns the original order, and verifies a different idempotency key is rejected after approval consumption without creating another order.

**Acceptance boundary:** code and CI evidence for this remediation are recorded; independent Security, Risk and Database review, deployed runtime-role/RLS and gateway verification, and external deployment/worker operational verification remain outstanding. This plan is not evidence of third-party sign-off. Issue #147 and Priority 7 remain open. Paper Trading only; no broker dispatch or Live Trading.


## 2026-12-10 — PR #153 runtime composition and worker verification

- PR #153 exact tested head: `e045fec6e595b89ad25ce3a5dc4cde00da5b3af9`; merged commit: `e9cb7c5b9c7eef2a060410b9b3ee93a5cbd5f2cf`.
- Added `build_paper_execution_runtime`, wiring approval issuance/revocation, PostgreSQL order admission, durable kill switch, reconciliation and `PostgresPaperExecutionWorkflow` through one authenticated `PostgresTenantDatabase`. It does not apply migrations, provision grants or create live/broker adapters.
- Added `PostgresOutboxWorker` for per-tenant lease claim, DB-local idempotent inbox processing, atomic handler/inbox transaction, acknowledgement, bounded retry/dead-letter and stop-event polling. It validates the connected database identity is non-superuser, NOBYPASSRLS, NOINHERIT, has no role memberships and owns no tenant tables. Bootstrap role changes are committed before worker transactions.
- Added DataGateway fail-closed probes for fresh/in-range observations, empty/out-of-range/stale/future observations, duplicate/out-of-order rows and invalid bounds.
- Added PostgreSQL 16 tests for DB-local worker effect exactly-once within the local transaction/inbox boundary, repeat-poll suppression, handler-write rollback and retry. Existing subprocess crash/restart lease reclaim and stale-token tests remain in the same PostgreSQL 16 suite.
- Existing PostgreSQL integration tests continue to cover signed approval expiry, revocation, audit, atomic revoke-vs-consume race, portfolio/instrument binding, kill-switch/order races and rollback.
- Exact-head PR checks: NEXORA CI **852 passed / 86 skipped**; Portfolio Optimizer **6 passed**; PostgreSQL Integration, PostgreSQL 16 Integration, Security, Browser E2E and OIDC/JWT all succeeded.

**Acceptance boundary:** this completes the new internal composition/worker implementation and its CI evidence, not deployment acceptance. Gateway probes are in-process DataGateway tests, not a probe of a deployed public/staging gateway. Production worker supervision, actual staging runtime grants/TLS/network, external backup/restore and measured RPO/RTO, and independent Security/Risk/Database reviews remain outstanding. Priority 7 and Issue #147 remain open. Paper Trading only; no broker dispatch or Live Trading.
