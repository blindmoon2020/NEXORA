# Phase 8 — API Security and Reliability

**Implementation status:** Core primitives added; GitHub CI and Security workflows passed on head `fc1dd277e787460c89540037b78f2538b116df1a`. Framework integration and distributed backend remain open.  
**Branch:** `phase8/api-security-reliability-main`  
**Baseline:** `main` (PR #38 remains separate and unmerged).

## Implemented in this change

- A thread-safe, bounded, deterministic sliding-window quota store keyed by authenticated tenant ID.
- Per-tenant isolation, request limit decisions, remaining/reset values and safe `Retry-After` / `X-RateLimit-*` headers.
- Fail-closed behavior on capacity/backend errors.
- Explicit rejection of the process-local store in multi-instance mode.
- Request body `Content-Length` and pagination upper-bound validation.
- Strict caller-supplied correlation-ID validation and opaque UUID generation when absent.
- Unit tests for tenant isolation, window expiry, invalid input, capacity exhaustion, headers and multi-instance safety.

## Important limits — not production-ready

1. The included store is process-local. A shared, atomic PostgreSQL/Redis adapter is still required for multi-worker or multi-instance deployment.
2. The repository currently documents the dashboard/API as a prototype; this change adds framework-neutral security primitives, not an integrated HTTP middleware or endpoint layer.
3. `Content-Length` validation alone does not bound chunked/streamed bodies. The eventual HTTP adapter must enforce streaming byte counts while reading.
4. Correlation IDs must be attached to audit records and response middleware by the eventual API integration. This module only validates/generates them.
5. The authenticated identity layer must supply the tenant ID; never trust a tenant ID directly from an untrusted request header or body.
6. Browser E2E and accessibility testing remain separate acceptance items.

## Required follow-up before Phase 8 exit

- Integrate the guards into the actual API/authentication boundary once the HTTP application entry point is established.
- Implement and integration-test a shared atomic store; demonstrate concurrency and multi-worker behavior.
- Add ASGI/HTTP tests for 413, 429, Retry-After, correlation propagation, auth/tenant isolation and streamed body limits.
- Add browser E2E and accessibility evidence.
- Run full CI and Security workflows; record exact test counts and workflow URLs.

## GitHub Actions evidence

Verified on head `fc1dd277e787460c89540037b78f2538b116df1a`:

- [NEXORA CI run #426](https://github.com/blindmoon2020/NEXORA/actions/runs/47787316938) — completed successfully; main test job and optional portfolio-optimizer job both passed.
- [NEXORA Security Checks run #234](https://github.com/blindmoon2020/NEXORA/actions/runs/47787317070) — completed successfully; unit tests, Bandit, pip-audit, secret scan, license inventory and SBOM generation/evidence verification passed.
- The available workflow/check metadata did not expose pytest's numeric passed/skipped counts; no count is inferred.

These runs validate the current PR head only. They do not close the remaining integration and distributed-deployment acceptance gates above.
