# Priority 7 — Execution Path Audit and SQLite Isolation

**Date:** 2026-12-09  
**Branch:** `priority7/sqlite-isolation-security-audit`  
**Status:** PR #144 merged; implementation and regression tests passed exact-head CI. Priority 7 is not accepted until deployment/composition enumeration, independent Security/Risk review and remaining gates pass.  
**Execution mode:** Paper Trading only. No broker dispatch or Live Trading.

## 1. Scope inspected

Reviewed the current `main` versions of:

- `src/nexora/api/app.py`
- `src/nexora/execution/workflow.py`
- `src/nexora/execution/postgres_store.py`
- `src/nexora/execution/postgres_approval.py`
- `src/nexora/execution/sqlite_ledger.py`
- `tests/test_postgres_integration.py`
- `tests/test_postgres_paper_order_store.py`
- `tests/test_paper_execution_workflow.py`

This is a repository source review and authored regression suite, not an external penetration test or independent third-party sign-off.

## 2. Execution entry-point inventory

### WSGI/API boundary

The WSGI dispatcher currently exposes health, session introspection, market-data reads and portfolio reads. It rejects non-GET methods globally and returns 404 for unknown GET paths. No order, paper-order, execution or trading route is present. Health reports `live_execution: false`.

A new independent regression module tests the absence of common order/execution paths for GET and POST and verifies the health response. These tests protect the current no-trading-route boundary; they do not prove that future API/mobile/worker code cannot bypass it.

### PostgreSQL service boundary

`PostgresPaperExecutionWorkflow` is the only reviewed PostgreSQL workflow service for risk-gated paper order admission. Its constructor requires concrete PostgreSQL order, approval and operations stores, a verifier, and the same tenant-database object for all three stores. It does not accept a SQLite ledger.

Submission validates paper mode, order/tenant inputs, optional FX evidence, durable halt state, the Risk Gate decision, and signed human approval. It resolves the instrument under authenticated tenant context, persists approval evidence, then calls the PostgreSQL order store. The order store performs signed-evidence binding, kill-switch interlock and approval consumption with order insertion atomically.

The initial workflow halt read is a fail-fast pre-check; the authoritative admission interlock remains inside PostgreSQL order creation. A failed order insert can leave a valid but unconsumed approval row; this is fail-closed for execution, but should be monitored/expired and is not a partially created order.

Fill recording requires matching fill/accounting evidence and delegates the durable fill plus accounting operation to the PostgreSQL store. No broker/custodian dispatch is implemented in this workflow.

### Legacy SQLite path

The legacy `PaperExecutionWorkflow` directly uses `SQLitePaperLedger` and the older replay-store interface. It is not the PostgreSQL execution service and must not be selected by production composition.

This branch changes its constructor to require explicit `legacy_mode=True`; the default now raises immediately. Existing SQLite workflow tests opt in explicitly. The SQLite ledger remains available for isolated legacy tests/local exercises and is not wired into the WSGI API. This is a compatibility isolation guard, not removal of the SQLite module.

## 3. Threat/control matrix

| Threat / bypass | Current control | New regression coverage | Remaining work |
|---|---|---|---|
| Accidental production selection of SQLite workflow | Constructor fails unless explicit legacy opt-in | Default-deny constructor test | Search/deployment composition audit and remove legacy production dependency |
| API order submission | No route; all non-GET methods rejected | GET 404 / POST 405 route probes | Repeat against deployed reverse proxy, gateway and future API/mobile endpoints |
| Live execution activation | Execution policy validates mode; API health says false; no broker dispatch in reviewed workflow | Health response test and existing live-mode rejection test | Runtime config, credential and network egress audit |
| SQLite fallback from PostgreSQL workflow | PostgreSQL workflow requires PostgreSQL store classes and shared database identity | Existing PostgreSQL workflow integration tests | Add explicit constructor negative tests with SQLite/mixed stores |
| Approval replay / tampering | Signed evidence verifier, DB evidence digest, nonce uniqueness, atomic consume | Existing approval replay, binding, revocation and concurrency integration tests | Independent verifier/trust-root review |
| Halt/admission race | PostgreSQL order transaction locks durable halt state | Existing independent-connection race tests | Expand to all future application entry points |
| Tenant cross-access | Authenticated tenant transaction and RLS | Existing tenant/RLS integration tests | Independent review of production DB roles, grants and deployed RLS |
| Crash / duplicate processing | Durable outbox/inbox/idempotency controls | Existing PostgreSQL concurrency/recovery suites | Operational crash drills and restore tests in Priority 8 |

## 4. Changes in this branch

1. `PaperExecutionWorkflow` is explicitly documented as legacy SQLite-only and now requires `legacy_mode=True`; default construction fails closed.
2. Existing SQLite workflow fixtures opt in explicitly.
3. New `tests/test_phase7_execution_boundary.py` probes common order/execution paths and verifies that the WSGI API exposes no trading routes and that health reports live execution disabled.

## 5. Acceptance gates

Priority 7 is **not yet accepted**. Required before closure:

- Exact-head required GitHub workflows pass, including PostgreSQL 16 integration and security checks.
- Add negative tests that instantiate `PostgresPaperExecutionWorkflow` with SQLite or mixed-store dependencies and verify rejection.
- Review all repository deployment/composition roots, worker entry points, CLI commands and scheduled jobs for direct SQLite ledger construction. The current API route audit alone is not sufficient.
- Run deployed gateway/proxy route probes and confirm no alternate method/path reaches an order handler.
- Independent Security and Risk reviewers inspect signed-approval trust binding, RLS/grants, kill-switch locking, runtime identity and paper-only network/credential boundary.
- Record any accepted exception or unresolved risk in the risk register with owner and expiry.

## 6. Explicit non-goals / safety

- No Live Trading, broker, custodian or exchange dispatch.
- No new order HTTP route.
- No changes to signature format, cryptographic algorithms, trust roots, trusted key material, KMS or HSM.
- No claim of production readiness, external penetration testing, or independent third-party approval.
- Priority 8 still owns deployed KMS/HSM, secrets rotation, TLS, backup/restore, measured RPO/RTO, worker supervision, observability and penetration testing.


## 7. Verified merge and CI evidence

- PR #144 merged to `main` at merge commit `8c465966e7bf69af1c2a6a055a561088f436db8e`.
- Tested PR head: `cb8b81f745f426bcba0602ed7488551e31ad0be9`.
- All six exact-head workflows passed: NEXORA CI, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI and Security Checks each reported 839 passed / 81 skipped.
- Post-merge main workflows for NEXORA CI, Security Checks and OIDC/JWT also passed; post-merge test and security logs each reported 839 passed / 81 skipped.
- This is GitHub CI evidence, not a substitute for external penetration testing or independent human Security/Risk sign-off.

## 8. Repository-wide source and entry-point inventory — 2026-12-09 follow-up

The GitHub recursive tree was retrieved successfully for the exact `main` commit following PR #145. GitHub reported 300 tree entries, `truncated=false`; the tree contained 272 file blobs. The Python package contains 80 Python source files under `src/`.

A source-level scan of the 80 package files found:

- The only `PaperExecutionWorkflow` implementation is in `src/nexora/execution/workflow.py`; it is the legacy SQLite workflow and requires explicit `legacy_mode=True`.
- `PostgresPaperExecutionWorkflow` is defined in the same file. No other package source file constructs or calls either workflow.
- `SQLitePaperLedger` is defined in `src/nexora/execution/sqlite_ledger.py`, imported by the legacy workflow, and re-exported from `src/nexora/execution/__init__.py`. No other package source file constructs it. This public re-export is a compatibility surface and is not, by itself, a production composition root.
- `PostgresPaperExecutionWorkflow` requires `PostgresPaperOrderStore`, `PostgresApprovalStore`, and `PostgresOperationsStore`, and verifies that all three reference the exact same tenant database object.
- `NexoraAPI` is the only discovered WSGI API composition boundary. Its dispatcher exposes health, session, market-data and portfolio-read routes only; non-GET methods are rejected globally and unknown GET routes return 404.
- `src/nexora/execution/postgres_outbox.py` contains outbox primitives (`claim`, `renew`, `acknowledge`, `reject`, `consume_once`) and lease ownership checks. It does not define a long-running worker class, worker main function, process supervisor, queue consumer service, or broker/webhook dispatcher.
- `tests/test_postgres_outbox.py` uses test-only multiprocessing to simulate a worker crash after a committed lease; this is test harness code, not a deployed worker.
- `src/nexora/ai/benchmark_runner.py` contains a module main guard for the benchmark CLI only; no execution or trading CLI was found.

The repository tree contains no `Dockerfile`, Compose file, `Procfile`, `main.py`, `cli.py`, `worker.py`, deployment manifest, or scheduled-job definition. `pyproject.toml` has no `[project.scripts]` or console entry point. The checked GitHub Actions workflows are CI/security/test workflows, not a deployed order or outbox worker.

**Conclusion:** the source-tree and package-level entry-point inventory is complete for the retrieved tree and scanned Python source files. No production execution worker or application composition root is present in this repository snapshot. Therefore there is no deployed worker entry point to audit or probe; the outbox lease API is currently infrastructure only. Priority 7 cannot be accepted as an operationally complete execution service until an explicit production composition root and worker lifecycle are designed, tested and independently reviewed. Do not infer that no external deployment exists outside this repository.

## 9. Additional constructor-boundary regression tests

This follow-up adds independent negative/positive unit tests for the PostgreSQL workflow composition boundary:

- A valid PostgreSQL order store, approval store and kill-switch adapter are accepted only when they share one database object.
- Mixed tenant database objects are rejected.
- A SQLite ledger cannot be substituted for the approval store or order store.
- A non-PostgreSQL kill-switch object is rejected.

These are constructor-boundary unit tests. They do not replace live PostgreSQL integration tests, deployed gateway probes, or review of external deployment configuration.

## 10. Independent review status and unresolved risks

This is an additional source-level review pass, not an independent third-party security assessment. The following require separate reviewers or a real deployed environment:

1. Independent Security reviewer: approval signature verifier implementation, trust-root provisioning/rotation/revocation, key custody, signing authority, and evidence canonicalization.
2. Independent Risk reviewer: decision digest completeness, Risk Gate policy assumptions, kill-switch ownership and recovery/clearance policy.
3. Database/security reviewer: production role grants, RLS FORCE policies, owner/BYPASSRLS exposure, migration privileges, and immutable audit enforcement under the actual runtime role.
4. Operations reviewer: worker lifecycle, lease renewal and shutdown, poison-event/dead-letter handling, observability, deployment identity, network egress, backup/restore and measured RPO/RTO.
5. Deployment owner: reverse-proxy/gateway route probes and confirmation that no external service or private deployment exposes an alternate execution path.

No Live Trading, broker dispatch or custodian connectivity is enabled. Paper Trading remains the only permitted mode.


## 11. Independent source-review finding — approval does not bind the target portfolio

**Finding ID:** P7-APPROVAL-001  
**Status:** Remediation implemented and merged in PR #148; exact-head PostgreSQL 16/Integration and all required CI checks passed. Independent Security/Risk/Database review remains pending.  
**Preliminary severity:** High, pending independent Security/Risk validation.

Pre-remediation source evidence:

- `paper_decision_digest()` in `src/nexora/execution/workflow.py` accepts and hashes order ID, symbol, side, entry, stop, equity, timestamp, sizing/risk values, FX evidence and the supplied risk-state fields. Its function signature and canonical payload do not include `portfolio_id`.
- `PostgresPaperExecutionWorkflow.submit()` receives `portfolio_id` separately, resolves the instrument, issues the approval against the decision digest, then passes the separately supplied portfolio ID to `create_approved_order()`.
- `PostgresPaperOrderStore.create_approved_order()` persists the supplied `portfolio_id` in `nexora.paper_orders`, but the signed approval evidence validation binds only the decision hash and action scope; it does not compare the requested portfolio to a portfolio identifier in the signed evidence.

**Risk hypothesis:** an approval for a risk decision may be reusable for a different portfolio belonging to the same tenant if the remaining signed decision fields and idempotency constraints match. The same missing context may also prevent the approval from proving which portfolio's risk state was reviewed. This is a source-level authorization-binding gap; exploitability and impact must be confirmed with a controlled PostgreSQL integration test.

**Required remediation before Priority 7 acceptance:**

1. Define the complete approval subject: tenant, portfolio, instrument, order intent, decision digest, risk-state version/evidence, policy version and action scope.
2. Ensure the trusted approver signs or cryptographically binds that exact subject; do not trust a caller-supplied portfolio ID after approval.
3. Persist and compare the same binding at issuance and atomic order admission.
4. Add a real PostgreSQL negative test: issue approval for portfolio A, attempt order admission for portfolio B under the same tenant, and require rejection with no approval consumption and no order insert.
5. Add positive same-portfolio test, idempotent retry test and cross-tenant negative test.
6. Review migration/backward-compatibility and signature verifier implications before changing the signed payload contract. No signature format, trust-root or KMS/HSM change is authorized by this audit alone.

PR #148 implements the portfolio/instrument binding described below. Do not describe Priority 7 as independently security-accepted until Security, Risk and Database reviewers complete their reviews. Paper-only remains mandatory.


## 12. Issue #147 remediation — portfolio/instrument subject binding

The implementation and rollout plan are recorded in `docs/ISSUE147_PORTFOLIO_BOUND_APPROVAL_REMEDIATION_PLAN.md`. PR #148 is merged at `904340dcb3a918ad95b37f55c7624ea5928afe88`.

The merged implementation:
- derives a versioned approval-subject SHA-256 digest from tenant, portfolio, instrument, base risk-decision digest and action scope;
- carries that digest through the existing `ApprovalEvidence.decision_sha256` field without changing the signature envelope, verifier interface, cryptographic algorithm or trust roots;
- stores target portfolio/instrument IDs on newly issued approval rows through migration `0017_approval_portfolio_binding.sql`;
- enforces tenant/portfolio and instrument foreign keys while leaving historical target-less approvals NULL and outside the strict signed path;
- independently recomputes the subject digest and compares stored target IDs before atomic approval consumption and order insertion.

A PostgreSQL integration regression test now attempts to reuse a signed approval for portfolio B after issuance for portfolio A, verifies rejection with no consumption and no order, then verifies the exact portfolio A request can consume the approval once.

**Engineering implementation and CI acceptance: passed. Independent security acceptance: pending.** Exact-head PR checks passed, including PostgreSQL 16, PostgreSQL Integration, Security, OIDC/JWT, Browser E2E, Test and Portfolio Optimizer. Post-merge main CI, Security, OIDC/JWT and Portfolio Optimizer also passed. Issue #147 remains open for independent Security/Risk/Database review and deployment verification. Priority 7 remains open. No Live Trading is enabled.


## 2026-12-10 — PR #151 verification update

- PR #151 (head `66ade2404b12fb2d8b3b6244776ce77304ef8033`) is merged to `main` at `1f3f8be09d75b9d3f69e619fb5937258366bc005`.
- PR #150 is also reported by GitHub as merged at the same merge commit; its original migration/trigger implementation is superseded in the final tree by the corrected PR #151 version of migration `0018_human_approval_immutability.sql`.
- Exact PR-head workflow evidence: NEXORA CI, NEXORA PostgreSQL Integration, PostgreSQL 16 Integration, NEXORA Security Checks, NEXORA Browser E2E and NEXORA OIDC JWT Verification all completed successfully. The PR Checks UI also showed Portfolio Optimizer successful.
- Post-merge `push` workflow evidence on merge commit: NEXORA CI, NEXORA Security Checks and NEXORA OIDC JWT Verification completed successfully. The combined commit-status endpoint returned no legacy status contexts; workflow-run evidence is the source used here.
- Migration 0018 intentionally adds no second trigger. It documents and checksum-tracks the existing authoritative approval immutability trigger; `SELECT 1;` keeps the migration executable without duplicate trigger ordering.
- PostgreSQL regression coverage now asserts the actual P0001/`psycopg.errors.RaiseException` from the existing guard, explicitly rolls back the failed transaction, verifies same-key replay returns the original order, and verifies a different idempotency key is rejected after approval consumption without creating a second order. Existing RLS and rollback-on-order-insert-failure tests remain in the suite.

**Current decision: implementation and exact-head CI gates for this remediation are passed; Priority 7 and Issue #147 are NOT closed/accepted.** The PR has no independent review submissions or review threads. Required remaining gates are independent Security, Risk and Database review; verification of deployed runtime roles/RLS and gateway route probes; and an explicit production composition/worker lifecycle design and operational test. Repository source inventory previously found no deployed worker/composition root in the repository snapshot; external deployments were not inspected. Paper Trading only; no broker dispatch or Live Trading.
