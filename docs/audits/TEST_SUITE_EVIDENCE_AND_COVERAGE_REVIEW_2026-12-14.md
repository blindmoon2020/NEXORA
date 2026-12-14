# Test Suite Evidence and Coverage Review — 2026-12-14

**Scope:** 19 remaining test modules reviewed after the focused source-code audit.
**Decision:** broad deterministic regression coverage exists, including PostgreSQL 16 and browser CI, but a significant portion of the suite is local, synthetic, legacy or test-double based. Passing tests do not establish production readiness.

## File-by-file results

| Test file | Result | Evidence / limitation |
|---|---|---|
| tests/e2e/test_dashboard_browser.py | PASS — browser smoke | Exercises local dashboard rendering/navigation; does not validate production identity, live licensed feeds or deployed API controls. |
| tests/test_core.py | LEGACY / LOCAL | Baseline domain tests use simplified in-memory/SQLite paths and float calculations; useful regression tests, not production PostgreSQL proof. |
| tests/test_eight_stage_foundation.py | LEGACY / PROTOTYPE | Exercises platform_foundation.py onboarding/suitability/portfolio examples; these modules are excluded from production. |
| tests/test_evidence_governance.py | PASS — synthetic evidence cases | Tests source diversity, confidence and freshness aggregation using caller-created evidence; no cryptographic source authentication. |
| tests/test_integration_hardening.py | LEGACY / SQLITE | Exercises local SQLite execution/ledger behavior and injected failures; not a PostgreSQL multi-tenant integration test. |
| tests/test_operational_hardening.py | LEGACY / SQLITE | Exercises local resilience/ledger behavior; does not validate real KMS, object storage, worker deployment or independent restore witness. |
| tests/test_phase12_closure.py | LEGACY / SQLITE | Validates local audit ledger closure and tamper cases; production audit uses PostgreSQL plus external anchoring. |
| tests/test_phase5_concurrency_crash_recovery.py | LEGACY / SQLITE | Concurrent SQLite transaction/restart tests; PostgreSQL 16 integration tests provide separate DB evidence. |
| tests/test_phase6_numeric_overflow.py | PASS — numeric regression | Covers finite-value, overflow and ill-conditioned numeric boundaries; deterministic synthetic inputs only. |
| tests/test_phase7_benchmark_runner.py | PASS — synthetic benchmark harness | Tests benchmark case selection, version and evaluation gates; synthetic cases do not establish independent model accuracy. |
| tests/test_phase9_resilience.py | PASS — contract-level resilience tests | Uses an in-memory fake store and hash-shaped clearance strings. It does not prove signed independent approval; PR #261 adds fail-closed verifier injection to the PostgreSQL recovery evidence path. |
| tests/test_postgres_portfolio_store.py | PASS — scripted SQL contract | Exercises tenant/scope/pagination query contract with a scripted connection; does not substitute for an actual PostgreSQL portfolio-store integration test. |
| tests/test_postgres_wal_pitr.py | PASS when enabled — PostgreSQL PITR drill | Starts an ephemeral PostgreSQL 16 instance and tests WAL archive/recovery. CI is ephemeral and not an offsite backup/restore witness or measured production RPO/RTO. |
| tests/test_postgresql_schema_contract.py | PASS — static schema contract | Checks SQL grants, RLS, triggers and migration invariants statically; actual database behavior is separately tested by PostgreSQL jobs. |
| tests/test_release_version.py | PASS — release metadata | Checks package, README and release markers for consistency; does not establish a signed/reproducible release artifact. |
| tests/test_runtime_composition.py | PASS with test-only verifier | Exercises runtime composition and fail-closed dependencies, but the test verifier accepts signatures for test purposes; no production KMS/OIDC provider is validated. |
| tests/test_web_dashboard.py | PASS — local WSGI boundary | Exercises local dashboard routes, headers, escaping and safe errors; no deployed CDN/WAF/TLS/session operations are evidenced. |
| tests/test_worker_service_config.py | PASS — static systemd hardening | Checks unit settings, credential loading, service identity and sandbox directives; no host-level systemd deployment or secret rotation witness. |
| tests/test_worker_supervision.py | PASS — in-process supervision | Tests bounded retry, backoff and graceful stop; does not prove process kill, host restart, network partition or multi-worker production recovery. |

## Findings

1. **TEST-EVIDENCE-001 — High, test classification:** local SQLite, in-memory fake and scripted-connection tests must be reported separately from real PostgreSQL 16 integration, browser E2E and external-provider acceptance. Do not combine all passing tests into a single production-readiness percentage.
2. **TEST-POSTGRES-002 — Medium, integration gaps:** portfolio-store query tests are scripted rather than actual PostgreSQL; extend real tenant/RLS integration for portfolio reads and concurrent pagination.
3. **TEST-PITR-003 — High, operational witness:** WAL/PITR CI uses ephemeral local infrastructure. It does not prove offsite immutable backups, independent restore witness or production RPO/RTO.
4. **TEST-CRYPTO-004 — Critical, external provider:** KMS, approval signature, recovery evidence and runtime composition tests use test doubles. A production cryptographic provider and independent security sign-off remain mandatory.
5. **TEST-MODEL-005 — High, model validation:** benchmark runner/evaluation fixtures are synthetic. They do not support claims of model accuracy, investment suitability or profitability.
6. **TEST-LEGACY-006 — Medium, scope clarity:** prototype/SQLite test modules remain useful for regression but must not be used as evidence that production PostgreSQL services are complete.

## Acceptance

- 19 previously unreviewed test files have focused review records.
- PostgreSQL 16, browser and deterministic tests are distinct evidence classes.
- No live data, independent model accuracy, offsite backup, production KMS or production RPO/RTO claim is approved by these tests.
- Stage 6 remains open pending remaining docs/config/script review and independent acceptance.
- 99% engineering acceptance is not established; Stage 7 remains blocked.
