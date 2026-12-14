# API and Operations Control Review — 2026-12-14

**Scope:** 5 API/operations source modules and 3 focused tests inspected on main.
**Review type:** focused static file-by-file review with PostgreSQL 16 role/RLS integration-test source inspection.
**Decision:** API surface is deliberately read-only and fail-closed in key paths; operational evidence/clearance verification and deployed multi-worker configuration remain open.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| src/nexora/api/app.py | PASS — restricted read-only API | Exposes health, session, licensed market-data display and read-only portfolio pages. No portfolio mutation or order/trading routes. Bounded WSGI body, strict query parsing, no-store/security headers and generic errors. |
| src/nexora/api_security.py | PASS — input and quota boundary | Tenant IDs, correlation IDs, pagination, request size and finite rate-limit policy are validated; in-memory store is bounded/thread-safe but explicitly single-process. |
| src/nexora/api_rate_limit_postgres.py | PASS — shared atomic quotas | Signed tenant context, RLS, least-privilege API role, database-clock fixed-window UPSERT, fail-closed backend errors and tenant-scoped pruning. |
| src/nexora/operations/postgres.py | PASS with governance gate | Authenticated tenant transactions and scopes for kill switch, reconciliation, recovery evidence, managed-key metadata and quarantine release. Several operations accept only a SHA-256 string or caller-asserted evidence flags; no verifier is invoked in these methods. |
| src/nexora/operations/resilience.py | PASS as evidence contracts; not proof by itself | Typed halt, recovery and reconciliation contracts validate shape/time/strict booleans. The module explicitly delegates backup/KMS truth to providers; RecoveryEvidence flags are supplied by the caller and are not cryptographically attested here. |
| tests/test_api_boundary.py | PASS — route and error boundaries | Confirms tenant-scoped session/portfolio/market-data reads, safe error mapping, bounded body, correlation IDs, and no sensitive write/trading routes. Market store is a test double. |
| tests/test_api_security.py | PASS — rate/input adversarial cases | Covers tenant isolation, concurrent quota, capacity/backend failure, malformed IDs, pagination, content length and correlation. In-memory tests are single-process only. |
| tests/test_postgres_api_rate_limit.py | PASS — PostgreSQL 16 role/RLS tests | Uses a dedicated API login/runtime role; checks atomic counter, RLS against mutable tenant GUC, no BypassRLS and no unrelated privileges. This is CI role evidence, not deployed Staging configuration. |

## Findings

1. **OPS-CLEARANCE-001 — High, independent approval:** Kill-switch resume accepts a caller-provided SHA-256 clearance digest; the store does not resolve or verify a signed independent approval record. A digest proves format, not that an independent Risk/Security reviewer approved the resume. Keep production resume blocked until it consumes governed, signed, tenant-bound clearance evidence.
2. **OPS-RECOVERY-002 — Critical production gate:** RecoveryEvidence.integrity_verified and tenant_scope_verified are caller-supplied booleans; record_recovery_evidence persists literal true values. No KMS/backup-provider attestation is verified here. Do not treat caller flags as proof of encryption, immutability, tenant isolation or successful restore.
3. **OPS-RECON-003 — High, maker-checker:** resolve_reconciliation_break accepts a caller boolean accepted_risk plus a hash; it does not verify independent approval or separation of duties. Outbox quarantine release similarly accepts an evidence digest without verifying the underlying evidence. Require signed approval and immutable evidence lookup.
4. **OPS-KEY-004 — High, key lifecycle:** managed-key methods persist caller-provided provider/algorithm/version/status metadata; they do not call a KMS/HSM or prove key generation, rotation, revocation or destruction. Production key custody remains unverified.
5. **API-DEPLOY-005 — High, multi-worker configuration:** API defaults to an in-memory limiter unless deployment explicitly injects PostgresAtomicWindowStore and enables require_shared_rate_limit_store. The constructor guard is positive, but no production server composition/deployment configuration is proven.
6. **API-SURFACE-006 — Positive guardrail:** API has no order, portfolio mutation, customer administration or live-trading routes. Health explicitly reports live_execution=false. Preserve this boundary until separate approvals and operational readiness are complete.

## Acceptance

- Public health and authenticated read-only endpoints are bounded; market-data reads pass DISPLAY purpose to the entitlement-enforcing PostgreSQL store.
- Multi-worker quota enforcement has PostgreSQL implementation and CI role/RLS coverage; deployed shared-store configuration is not evidenced.
- Kill-switch resume, reconciliation acceptance, quarantine release, recovery evidence and KMS metadata are not independently verified by the current operations layer.
- No live execution route is exposed.
- This review covers the listed 8 files only and does not complete the 344-file Stage 6 inventory.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
