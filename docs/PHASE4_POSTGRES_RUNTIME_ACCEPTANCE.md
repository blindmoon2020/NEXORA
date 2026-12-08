# NEXORA Phase 4 — PostgreSQL Runtime Acceptance Report

**Scope:** PostgreSQL runtime guardrails introduced by Phase 4  
**Reviewed PR:** [#72](https://github.com/blindmoon2020/NEXORA/pull/72)  
**Exact validated head:** `dfd1bd8f4967ef59d30643e85990ef59de74a949`  
**Base:** `main` at `a83e862ceaa320f4a6eb5f80cbc22a4b55848031`  
**Validation date:** 2026-12-08  
**Execution mode:** Disposable PostgreSQL 16 CI service; paper-only; no production/customer data

## Implemented and verified

- Tenant identity is authenticated before a pool connection is checked out.
- The verified tenant context is set with transaction-local `set_config(..., true)` before application queries.
- Statement, lock and idle-in-transaction timeouts are applied transaction-locally.
- Pool size and connection checkout timeout are bounded; waiting-client capacity is now configurable with a strict integer range of 1–1000 (default 100).
- The DSN factory requires `sslmode=verify-full` by default; disabling TLS verification requires an explicit opt-out.
- Unverified tenant membership is rejected before connection checkout.
- Real PostgreSQL integration tests verify tenant context and all three timeout settings on a live PostgreSQL connection.
- A forced rollback followed by reuse of the same single-connection pool verifies that tenant and timeout settings do not leak to the next borrower.
- The PostgreSQL Integration workflow now runs the Phase 4 runtime acceptance tests on PostgreSQL 16.

## Exact-head CI evidence

All required workflows passed on the exact head above:

| Workflow | Result |
|---|---:|
| NEXORA CI | 663 passed, 46 skipped |
| PostgreSQL Integration (PostgreSQL 16) | 41 passed |
| Security Checks | Success |
| Browser E2E (Chromium) | Success |
| OIDC/JWT Verification | Success |
| Optional Portfolio Optimizer | Success |

The skipped tests in the base suite are optional-dependency/integration tests executed in their dedicated workflows. The PostgreSQL Integration job installed the optional PostgreSQL dependencies and executed its complete selected suite against the disposable PostgreSQL 16 service.

## Remaining engineering review item

**Engineering foundation estimate: 99%.** The remaining 1% is reserved for independent code/security review and closure of any findings. This is not a production-readiness score.

## External operational gates — not simulated by CI

- Verify `sslmode=verify-full` with the actual staging database endpoint and trusted CA chain.
- Verify effective grants and RLS behavior using the actual non-owner staging service identity.
- Measure pool exhaustion, wait timeout, cancellation, reconnect and database failover under representative concurrent load.
- Verify managed PostgreSQL TLS, network isolation, backup/PITR and witnessed restore procedures.

These external gates are not represented as completed by the CI evidence above. No production database was accessed. Broker connectivity and live execution remain disabled.
