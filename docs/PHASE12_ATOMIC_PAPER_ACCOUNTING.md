# Phase 12 — Atomic Paper Execution and Accounting

**Merged PR:** [#45](https://github.com/blindmoon2020/NEXORA/pull/45)  
**Merge commit:** `b18d0731ed88f3a816151f39f559b90ece0953f7`  
**Validated implementation head:** `db81a3955e56b3da58c4cf08d0f51ffff2d9e857`  
**Scope:** Local SQLite paper ledger only  
**Execution safety:** Paper-only; no broker connectivity or live trading  
**Engineering status:** 99% — implementation and automated functional acceptance pass; independent review remains open

## Objective

Prevent a paper order fill from being persisted without its corresponding accounting effect. Order state, fill evidence, cash, positions, realized P&L, fees and audit evidence must commit or roll back together.

## Implemented controls

- `SQLitePaperLedger.apply_fill_and_accounting` validates that order and accounting representations describe the same economic event.
- A single `BEGIN IMMEDIATE` transaction persists order state, order fill, accounting fill, accounting state and audit evidence.
- Identical duplicate fills are idempotent; conflicting or partial duplicates fail closed.
- The legacy `apply_fill` entry point requires an `AccountingFill` and delegates to the atomic operation.
- Accounting inputs reject invalid types, non-finite values and Boolean-as-number values.
- Audit events use a SHA-256 event digest and a sequential hash chain.
- SQLite triggers reject ordinary application-level UPDATE/DELETE attempts against audit rows.
- Legacy audit schema migration validates the original event hashes before creating chain metadata.
- Existing chain metadata that is erased, inconsistent or only partially present causes initialization to fail closed; it is not silently regenerated.
- `PaperExecutionWorkflow.record_fill` is the workflow-facing atomic entry point.

## Automated functional acceptance

- Atomic success across order, accounting and audit tables.
- Duplicate idempotency and conflicting duplicate rejection.
- Mismatched economic event rejection.
- Injected audit-write failure rolls back every related table.
- Unknown order and invalid accounting inputs fail closed.
- Restart recovery and concurrent duplicate submission.
- Legacy `apply_fill` bypass prevention and valid compatibility routing.
- Ordinary audit UPDATE/DELETE rejection.
- Privileged tampering detection.
- Legacy fill without matching accounting evidence rejected without partial writes.
- Valid pre-chain schema migration.
- Erased chain metadata and partial chain schema rejected.

## Exact-head validation evidence

### Validated implementation head `db81a3955e56b3da58c4cf08d0f51ffff2d9e857`

All five push workflows and all five pull-request workflows completed successfully:
- NEXORA CI
- Security Checks
- PostgreSQL Integration
- Browser E2E
- OIDC/JWT Verification

### Merged main commit `b18d0731ed88f3a816151f39f559b90ece0953f7`

- NEXORA CI: success — **499 passed, 29 skipped**.
- Optional portfolio optimizer job: success.
- Security Checks: success, including SAST, dependency audit, secret scan, license inventory and CycloneDX SBOM verification.
- OIDC/JWT Verification: success.

PostgreSQL and Browser E2E were both successful on the exact validated PR implementation head; the merge commit itself reran CI, Security and OIDC on `main`.

## Remaining gates — not represented as completed

1. Independent reviewer must inspect transaction boundaries, schema migration and failure/recovery behavior and record findings.
2. Legacy fills without matching accounting evidence require a separately approved reconciliation/backfill procedure before any operational migration.
3. The public repository requires a history-wide Git-object secret review; the passing CI secret scan is not evidence that every historical object was independently reviewed.
4. SQLite triggers and a local hash chain are not tamper-proof against an actor with direct privileged access to the database file.
5. External immutable/WORM audit storage, encrypted backups and witnessed restore drills are separate operational controls.

## Certification decision

**Phase 12 engineering implementation and automated functional test scope: 99%.** The exact-head functional, PostgreSQL, browser, security and OIDC checks passed. The final 1% is reserved for an independent code review and recorded closure of its findings; this review must not be self-certified.

This is not PostgreSQL accounting parity, multi-process deployment validation, broker settlement, tax-lot accounting, production financial reconciliation or production readiness.

Live execution remains disabled.


## PR #44 remediation ported onto current main

The original PR #44 branch was based on an outdated main commit and had diverged from current main. It also used migration number `0008`, which is now assigned to Phase 5 entitlement territory/retention. The PostgreSQL accounting implementation has therefore been ported onto a fresh branch from current main and assigned migration `0009_paper_accounting.sql`; the stale PR is not merged.

### SQLite audit and legacy-fill controls
- New fills fail closed when any historical order fill lacks accounting evidence.
- A legacy fill can be reconciled only when order and accounting representations match exactly and a non-empty reviewer and reason are recorded.
- Reconciliation, accounting state and chained audit evidence are committed in one SQLite transaction.
- Audit verification now checks the hash chain, exact accounting-fill coverage and absence of unaccounted order fills.
- Paper fill and accounting-fill evidence are append-only at the SQLite trigger boundary.
- A backup is created with SQLite's online backup API, then integrity-checked and reopened to verify the audit chain.

### PostgreSQL accounting parity
- Migration `0009_paper_accounting.sql` creates tenant-isolated accounting accounts, positions, fills and audit tables with forced RLS.
- Dedicated NOLOGIN/NOSUPERUSER/NOBYPASSRLS function owner controls SECURITY DEFINER execution; PUBLIC execution is revoked.
- Authenticated API store methods require explicit `paper_account:initialize`, `paper_order:fill` and `paper_accounting:audit:read` scopes.
- PostgreSQL functions persist order state, fill, cash, positions, realized P&L, fees and audit evidence atomically.
- Integration tests use PostgreSQL 16, a non-owner runtime role, explicit function EXECUTE grants, tenant context, duplicate-fill idempotency, rollback and tamper-detection cases.

### Current acceptance gates
The implementation is not certified until the exact PR head passes NEXORA CI, Security, PostgreSQL Integration, Browser E2E and OIDC/JWT workflows. The original PR #44 failures are not bypassed. The fresh remediation PR must be independently reviewed before any engineering-completion score is raised.

## PR #69 — current-main remediation and exact-head acceptance

The stale PR #44 branch was not merged. It was superseded by PR #69, freshly ported from current main. The paper accounting migration was renumbered from 0008 to 0009 because 0008 is the Phase 5 territory/retention migration.

- PR #69 merged as `922c109782eb57d728fa48e63f626b696818673c`.
- Exact PR head: `f5f32b039328a53da48f9cf38169811c896afd43`.
- NEXORA CI: 658 passed, 41 skipped.
- Security Checks, PostgreSQL Integration (PostgreSQL 16), Browser E2E and OIDC/JWT: all successful on the exact PR head.
- The dedicated function owner is NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT, owns no tables, has no memberships, has a pinned search path, and does not expose SECURITY DEFINER execution to PUBLIC.
- PostgreSQL integration explicitly grants function EXECUTE only to its disposable authenticated test role.

PR #70 subsequently extended the runtime-role tests to verify these function-owner properties and the new Phase 9 evidence controls.
