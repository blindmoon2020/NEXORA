# Phase 8 — API Security and Reliability

**Implementation status:** 99% repository engineering implementation verified after PR #54; original Phase 8 foundation PR #39 and quota hardening PR #54 are merged. Production deployment remains subject to environment-specific provisioning and independent operational approval.
**Branch:** `phase8/api-security-reliability-main`
**PR:** [#39](https://github.com/blindmoon2020/NEXORA/pull/39)
**Baseline:** `main`; PR #39 merged.

## Implemented

### Tenant-aware request throttling
- The real WSGI `NexoraAPI` boundary authenticates the bearer token and resolves active tenant membership before consuming quota.
- Tenant ID is taken from the authenticated principal, not trusted as a standalone quota key.
- HTTP 429 responses include `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining` and reset metadata.
- Backend failures fail closed with HTTP 503; no request is granted when quota state cannot be checked.
- Local in-memory sliding-window backend is for single-process development/testing only.
- Multi-worker mode rejects non-shared stores at construction.

### Shared PostgreSQL quota backend
- Migration `0005_tenant_rate_limits.sql` creates the quota table with forced Row-Level Security (RLS).
- `PostgresAtomicWindowStore` uses an atomic PostgreSQL UPSERT and database clock, so concurrent workers share one tenant counter and do not depend on host clock synchronization.
- The production backend uses a fixed window; the local in-memory development backend uses a sliding window. Production policy and monitoring must account for fixed-window boundary bursts.
- Quota cleanup is scoped to one authenticated tenant and is not an unrestricted cross-tenant delete.
- A real multi-connection concurrency integration test verifies that parallel requests cannot exceed the quota.

### Request boundary
- `Content-Length` is parsed strictly and oversized requests are rejected with HTTP 413.
- WSGI input is wrapped with a bounded reader so unknown-length streams cannot be read beyond the configured byte cap.
- Transfer-Encoding is rejected at this WSGI boundary; deploy behind a standards-compliant reverse proxy that normalizes request framing and independently enforces the same or a smaller body limit.
- Current exposed endpoints are read-only GET endpoints. Unsupported write methods remain HTTP 405.
- Market-data page size is capped at 100; portfolio page size is capped at 50.

### Correlation and evidence
- Every response carries `X-Correlation-ID`.
- Valid caller IDs are propagated; malformed IDs are replaced with a fresh opaque UUID and are never echoed.
- The ID is also placed in `environ["nexora.correlation_id"]` for downstream request/audit integration.
- Unit tests cover HTTP 429, Retry-After, backend failure, 413, malformed content length, transfer encoding, correlation propagation, page-size limits and bounded stream reads.

## Production provisioning

Apply migrations `0001` through `0005` using the controlled database migration identity. Then grant the dedicated runtime role only the required table privileges (replace the role name with the actual deployment role):

```sql
GRANT USAGE ON SCHEMA nexora TO nexora_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE
ON nexora.tenant_rate_limits
TO nexora_runtime;
```

The runtime role must not have `BYPASSRLS`; RLS must remain enabled and forced. The application must inject a shared `psycopg_pool.ConnectionPool` into `PostgresAtomicWindowStore`, wrap it in `TenantRateLimiter`, and construct `NexoraAPI(..., rate_limiter=limiter, require_shared_rate_limit_store=True)`. Do not deploy the default in-memory backend across multiple workers.

No database password, token, or provider credential belongs in this repository. Supply DSNs through the deployment secret manager and require TLS with certificate verification as enforced by the existing PostgreSQL connection factory.

## Validation gates

- [ ] CI full unit suite passes on final PR head.
- [ ] Security workflow (Bandit, pip-audit, secret scan, license inventory and SBOM) passes on final PR head.
- [ ] PostgreSQL migration, RLS and concurrent multi-connection integration test pass.
- [ ] No Critical/High findings remain in the changed code.
- [ ] HTTP-level 401/403/413/429/503 and tenant-isolation regression tests pass.
- [ ] Browser E2E and accessibility checks are recorded for any UI touched by this phase.
- [ ] Independent review confirms runtime-role grants, RLS, proxy request framing and shared-pool configuration.

Passing CI alone does not authorize production deployment. This phase does not enable portfolio mutation, broker connectivity or live trading.

## Workflow evidence

Final run URLs and exact test totals will be added only after the current head's workflows have completed. Earlier workflow runs on the initial primitives commit are not evidence for the integrated implementation.

## Final validation — commit `157c6b8c790a3c391ad53aaa63a96dcd89113018`

All required workflows completed with `success` on the same final commit:

- [NEXORA CI #475](https://github.com/blindmoon2020/NEXORA/actions/runs/47794211550): **440 passed, 15 skipped**; optional portfolio optimizer: **6 passed**.
- [NEXORA Security Checks #282](https://github.com/blindmoon2020/NEXORA/actions/runs/47794211350): **440 passed, 15 skipped**; Bandit reported **0** Low/Medium/High issues; pip-audit reported no known vulnerabilities; secret scan, license inventory and CycloneDX SBOM verification completed successfully.
- [PostgreSQL Integration #160](https://github.com/blindmoon2020/NEXORA/actions/runs/47794211348): **11 integration tests passed**, including migration 0005, forced RLS, tenant isolation and concurrent multi-connection quota enforcement.
- [Browser E2E #21](https://github.com/blindmoon2020/NEXORA/actions/runs/47794211460): **2 Chromium E2E tests passed**, covering keyboard navigation, mobile menu behavior, accessible landmarks and local-only Risk Gate interaction.

## Phase 8 acceptance result

- [x] Actual WSGI API/authentication boundary enforces tenant quotas.
- [x] Shared atomic PostgreSQL quota backend implemented and injected through the API constructor.
- [x] Forced RLS and cross-tenant quota isolation verified against PostgreSQL 16.
- [x] Multi-connection concurrency test proves quota cannot be exceeded by parallel workers.
- [x] Request size, unsupported body framing, pagination, correlation propagation, 413 and 429 behavior covered.
- [x] Fail-closed 503 behavior covered for unavailable quota storage.
- [x] Browser E2E and keyboard/accessibility regression checks pass.
- [x] Unit, security, optimizer and PostgreSQL integration workflows pass on the final head.

## Remaining production deployment controls

These are deployment approvals/configuration, not incomplete Phase 8 code:

1. Apply migration 0005 through the controlled migration identity.
2. Provision the dedicated runtime database role with only schema/table privileges; keep `BYPASSRLS` disabled.
3. Inject the shared PostgreSQL pool and set `require_shared_rate_limit_store=True` in the deployed API.
4. Supply TLS-verified DSN through the secret manager; enforce request framing/body limits at the reverse proxy too.
5. Verify production identity provider, quota policy and alert thresholds in staging before customer traffic.

Passing CI does not authorize production deployment. Portfolio mutation, broker connectivity and live trading remain disabled.


## Phase 8 engineering re-audit — additional acceptance coverage

A file-level re-audit identified two areas needing stronger executable evidence despite the earlier Phase 8 acceptance record:

1. The process-local rate-limit clock accepted booleans because Python treats `bool` as an integer. It now rejects booleans, non-numeric values, NaN and infinities, matching the strict PostgreSQL adapter contract.
2. PostgreSQL integration coverage is extended beyond concurrent quota enforcement to verify that the database clock—not a caller-supplied timestamp—controls fixed-window rollover, and that expired-counter pruning deletes only the requested tenant's row. A denied-but-active tenant request refreshes its activity timestamp while the quota row is locked, preventing cleanup from deleting a continuously throttled tenant's counter and resetting its quota. Invalid retention values fail closed.

New tests are run in the PostgreSQL 16 integration workflow, not SQLite mocks. Final acceptance and score remain pending exact-head CI and review of the complete PR diff. Independent penetration testing, deployed reverse-proxy/TLS validation, production observability and staging least-privilege verification remain external gates. No production or live-trading authorization is implied.


## Phase 8 final engineering acceptance — 99%

**Verified main commit:** `43abf298c9ae98e93ab15030f80a7e14221646c7`

PR #54 added the following validated corrections:
- Strict process-local quota clock validation rejects booleans, non-numeric values, NaN and infinities.
- PostgreSQL 16 tests prove fixed-window rollover is controlled by the database clock rather than caller-supplied time.
- PostgreSQL 16 tests prove cleanup is tenant-scoped and cannot delete an actively throttled tenant's quota row: denied requests refresh `last_seen_at` while the row is locked.
- Invalid pruning retention values fail closed.

Exact-head PR #54 checks all succeeded:
- NEXORA CI: **508 passed, 36 skipped**.
- Portfolio Optimizer: **6 passed**.
- PostgreSQL 16 integration + Phase 11 runtime-role suite: **32 tests passed**.
- Security Checks: success; Bandit reported no issues, pip-audit reported no known vulnerabilities, secret scan/license inventory/SBOM checks passed.
- Browser E2E: success.
- OIDC/JWT verification: success.

The same merged main commit's push CI, Security and OIDC workflows also completed successfully.

**Engineering decision: 99%** for repository implementation and automated test acceptance. The remaining 1% is reserved for independent penetration/security review and closure of any findings.

### Remaining production/deployment gates
1. Independent penetration test and documented authorization/abuse-case review.
2. Production reverse-proxy request-framing, TLS/HSTS/security-header verification.
3. Staging verification of the actual identity provider, shared PostgreSQL pool, least-privilege runtime grants and quota alert thresholds.
4. Production observability, SLO/alerting and load/abuse acceptance at agreed institutional traffic levels.

Passing CI does not authorize production deployment. Portfolio mutation, broker connectivity and live trading remain disabled.


## Final file-level audit record — 2026-12-08

**Audit baseline:** main commit `1f08b7a70920061eae319eb2ac01d2f91a5eddf0` (includes PR #54 code and PR #55 audit documentation).

| Audit area | Evidence reviewed | Result |
|---|---|---|
| Authentication and tenant binding | WSGI API boundary and authenticated-principal tenant quota selection | Automated regression coverage present |
| Rate-limit correctness | Atomic PostgreSQL upsert, database clock, concurrency, boundary rollover and active-denied-request cleanup | PostgreSQL 16 integration tests pass on PR #54 head |
| Tenant isolation | Forced RLS migration 0005 and tenant-scoped quota maintenance | PostgreSQL integration tests pass on PR #54 head |
| Fail-closed behavior | Quota-store unavailable, invalid request framing, oversized body and unsupported method | Automated unit/API tests present |
| Request limits and metadata | Bounded stream, pagination caps, correlation ID normalization, HTTP 413/429/503 | Automated tests present |
| Security supply chain | Bandit, pip-audit, secret scan, license inventory and CycloneDX SBOM workflow | Security workflow passed |
| Mainline regression | Exact main commit `1f08b7a70920061eae319eb2ac01d2f91a5eddf0` | 508 passed, 36 skipped; optimizer 6 passed; OIDC/JWT passed |
| Browser/accessibility | Chromium E2E and keyboard accessibility suite | Passed on PR #54 exact head |

### Audit findings and disposition

- The earlier clock validation defect (Python booleans accepted as numeric timestamps) was corrected and covered with invalid-type/NaN/infinity tests.
- The earlier cleanup defect (a continuously throttled tenant could have its quota row deleted and counter reset) was corrected by refreshing `last_seen_at` for denied active requests under the row lock; PostgreSQL integration coverage verifies tenant-scoped cleanup.
- Fixed-window boundary behavior is explicit and uses PostgreSQL time. Production quota settings must still account for fixed-window boundary bursts.
- The WSGI application rejects Transfer-Encoding at its own boundary. Production deployment must use a standards-compliant reverse proxy that normalizes framing and enforces an equal or smaller body cap.
- The local in-memory rate limiter remains development-only; multi-worker configuration requires the shared PostgreSQL store.

### Final engineering conclusion

**Phase 8 = 99% repository engineering implementation.** The source-level audit, negative-path tests, PostgreSQL 16 integration, browser checks, security workflow and exact-main CI evidence are recorded. The final 1% is deliberately reserved for independent penetration testing and deployment verification (real identity provider, least-privilege staging grants, TLS/reverse-proxy framing, production alerting/SLOs and institutional load/abuse profile). These checks require a controlled staging/production-like environment and cannot honestly be certified from GitHub CI alone.

This is an engineering audit conclusion, not a production-readiness or regulatory-compliance certificate. Portfolio mutation, broker connectivity and live trading remain disabled.
