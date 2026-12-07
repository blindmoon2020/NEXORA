# Phase 8 — API Security and Reliability

**Implementation status:** Integrated implementation submitted for CI validation. Phase exit remains evidence-gated until unit, security, and PostgreSQL integration workflows pass on the final head.
**Branch:** `phase8/api-security-reliability-main`
**PR:** [#39](https://github.com/blindmoon2020/NEXORA/pull/39)
**Baseline:** `main`; no merge performed.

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
