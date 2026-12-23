# Changelog

## Unreleased — P2 tenant membership administration (2026-12-23)

- Added migration 0033 for tenant-scoped membership change requests, immutable decision fields, one-time approval nonces and append-only identity audit.
- Added an internal PostgreSQL identity-admin store with trusted server time, signed tenant context, idempotency, independent signed approval, recent-MFA step-up and atomic approval-nonce/membership/audit transactions.
- Added tenant-only emergency suspension; it does not revoke a JWT globally or affect the same subject's other tenant memberships.
- Blocked the membership workflow from granting the global `identity:session:revoke` scope; legacy manual assignments remain a separate production blocker.
- Added PostgreSQL 16 integration coverage for independent approval, self/cross-tenant denial, privileged-role approval, invalid signatures, nonce replay, idempotency conflicts, rollback recovery, least privilege and append-only evidence.
- No administration API route, invitation flow, global session-revocation route, consent policy, retention period or production identity claim is introduced. PR #339 exact-head CI is pending.

## Unreleased — Tenant-bound keys and Stage 6 reconciliation (2026-12-15)

- Merged PR #281 after all six exact-head workflows passed: NEXORA CI, Security Checks, PostgreSQL Integration including WAL/PITR, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT.
- Migrations 0028 and 0030 bind context-signing keys to tenant UUIDs, enforce immutable (key_id, tenant_id) identity, and prevent duplicate stored per-tenant signing material.
- Runtime catalog audit now verifies tenant binding, NOT NULL/UUID/FK, composite key, enabled immutability trigger and valid unique signing-material index without requiring private-schema USAGE from the read-only auditor.
- Merged PR #282 after all six exact-head workflows passed: the administrative provisioner now stores the same SHA-256-derived tenant key used by API, PostgreSQL, Outbox and Restore services; legacy revocation is guarded to pre-0028 schemas; derivation/UUID regression tests and operator runbooks are included.
- Reconciled Stage 6 inventory: 373 tracked files; 372 audit targets excluding the matrix itself; 267 focused review records; 105 NOT_REVIEWED. This is inventory coverage only, not engineering completion. Stage 6 remains open; Stage 7 has not started.
- Production KMS/HSM custody, independent restore witness, production approval verifiers, independent Quant sign-off and licensed real-price Staging remain external blockers.

## Unreleased — P1–P4 security, identity, suitability and data validation (2026-12-13)

- Added tenant-scoped PostgreSQL append-only egress audit persistence and PostgreSQL 16 RLS/immutability tests.
- Wired request-scoped model orchestration to persist egress audit before any external adapter call; missing or failed audit and missing/rejected trusted vendor approval verifier deny the call.
- Added PostgreSQL tenant-membership scopes and issuer/JTI-hash revocation with fail-closed authentication; added trusted JWKS host policy and action-specific recent-MFA step-up validation.
- Made liquidity need mandatory for profile assessment and explicitly preserved human-review-only, non-psychometric, non-approval semantics; no unapproved numeric liquidity thresholds were introduced.
- Added independent internal covariance/FX-stress reference tests and documented free-data rights, model limitations, and Staging admission gates.
- Hardened PostgreSQL pool construction to reject missing revocation/key configuration before allocation and close pools on constructor failure; enforced signed worker subject/scope for outbox state, inbox and quarantine operations.
- Verified PostgreSQL RiskState snapshot hashes on every read and added corruption-injection regression coverage; invalid account keys and malformed snapshots fail closed.
- Rejected future-dated PostgreSQL RiskState writes and reads relative to the authenticated request timestamp.
- Completed a static sweep of all 27 PostgreSQL migrations: 37 tenant-owned tables use forced RLS; documented the global instrument reference table, private-schema ACL model and incomplete Staging runtime grant manifest.
- Stage 6 remains incomplete; no production market-price feed, external Quant sign-off, production IdP/KMS, or Stage 7 acceptance is claimed.


## Unreleased — Backup/Recovery Stage 4 worker resilience

- Added bounded PostgreSQL outbox worker supervision with capped exponential restart backoff, fail-fast privilege/configuration handling, interruptible graceful stop and lifecycle callbacks.
- Changed per-event retry scheduling to deterministic capped exponential backoff and bounded attempt/lease/timer configuration.
- Added tenant-isolated immutable quarantine records and one-time scoped release. The release evidence digest is included in the hash-linked audit event and checked by restore verification.
- Separated worker INSERT-only quarantine privileges from the operations role required for release.
- Added PostgreSQL 16 tests for stale lease fencing, connection termination, actual service-container restart, lease reclaim, quarantine/release, and restore reconciliation of outbox/quarantine state.
- Added the fail-closed `nexora-worker` CLI, protected DSN credential-file support, structured lifecycle logs, hardened systemd template and free local role-provisioning script.
- Exact PR #203 head passed all six required workflows; NEXORA CI reported 924 passed and 93 skipped. Post-merge main workflows also succeeded.
- Production handler implementation, Linux/systemd deployment, LOGIN identities, persistent Staging, TLS, KMS/HSM, immutable remote backup, monitoring/alerts, independent sign-offs and production RPO/RTO remain external gates. Paper Trading only; Live Trading remains disabled.

## Unreleased — Phase 11 runtime database security

- Added a PostgreSQL runtime-role acceptance suite for forced RLS, non-owner/NOBYPASSRLS identity, append-only DELETE restrictions and tenant-context isolation.
- Expanded OIDC/JWKS workflow triggers to main, Phase 8–11 branches and pull requests targeting main.
- Added the evidence-based Phase 1–10 engineering audit and corrected stale Phase 8/10 merge records.
- Phase 11 software foundation assessed at 98% after CI, Security, PostgreSQL 16, Browser E2E and OIDC/JWKS passed on the reviewed implementation head. Staging runtime-role review remains open.

## Unreleased — Phase 10 quantitative and data validation

- Added point-in-time dataset snapshots with deterministic content hashes, revision selection and future-data exclusion.
- Added historical universe membership and corporate-action revision controls to prevent survivorship and look-ahead bias.
- Added strict feature/label temporal alignment and pre-registration-before-sample enforcement.
- Added reproducible research run manifests bound to preregistration, dataset snapshot, code revision, configuration and execution costs.
- Extended execution costs to include borrow, nonlinear market impact and currency conversion.
- Added correlation-breakdown, HHI concentration and ADV-participation liquidation stress metrics.
- Added authenticated PostgreSQL research persistence with tenant scopes, snapshot idempotency and separate independent-reviewer authorization.
- Added migration 0007 with forced tenant RLS, append-only evidence and replication reviewer constraints.
- Licensed point-in-time vendor data, independent quant replication, venue cost calibration and crisis validation remain external gates.

## Unreleased — Phase 9 operational resilience

- Added managed KMS/HSM signer contracts, key lifecycle metadata, atomic approval-to-paper-order transaction, tenant kill switch, reconciliation evidence and recovery metrics.
- Merged PR #40; automated CI, security, PostgreSQL and browser workflows passed on the reviewed PR head.
- Engineering foundation assessed at 98%; production KMS, immutable encrypted backup, witnessed restore drills and staging runtime validation remain outstanding.


## Unreleased — Phase 5 entitlement-aware market data API

- Added a configurable GET market-data observations endpoint with tenant authentication, market-data scope enforcement and display-purpose licensing.
- Added a read-only tenant portfolio summary endpoint with `portfolio:read`, PostgreSQL RLS and keyset pagination.
- Added strict query validation, bounded pagination, opaque error responses and Decimal-safe JSON serialization.
- Added API contract tests and enabled CI, PostgreSQL and OIDC workflows for Phase 5 branches.
- Portfolio writes, order APIs and live execution remain unavailable.

## Unreleased — Phase 4 PostgreSQL runtime guardrails

- Applied transaction-local statement, lock and idle-in-transaction timeouts after verified tenant RLS context.
- Bounded PostgreSQL pool size, configurable waiting-client capacity (1–1000), connection checkout timeout and application name; retained TLS verify-full as the default.
- Added real PostgreSQL 16 runtime tests for tenant context, transaction-local statement/lock/idle timeouts, rollback isolation and pooled-connection reuse.
- Exact PR #72 head passed NEXORA CI (663 passed/46 skipped), PostgreSQL Integration (41 passed), Security, Browser E2E, OIDC/JWT and optional optimizer; Phase 4 engineering foundation estimate is 99%, with independent review and actual staging validation still open.
- Enforced fresh, timezone-aware MFA evidence on PostgreSQL paper-order creation, rejecting stale and future timestamps.
- Added real PostgreSQL integration coverage for approval/order atomicity, idempotent retry and rollback after a forced insert failure.
- Added accepted-only market-observation reads with bounded keyset pagination, Decimal precision preservation, active provider/instrument/purpose entitlement checks and a matching PostgreSQL composite index.
- Live trading remains disabled; no production readiness claim is made.

## Unreleased — Phase 2 engineering

- Hardened Data Gateway, Candle validation, data-quality inspection and Risk Gate against boolean/coercible numeric inputs and invalid provider observations.
- Added durable tenant-scoped SQLite approval nonce consumption; production KMS/database and atomic order-plus-approval transaction remain pending.
- Added a minimal WSGI API boundary with bearer authentication, server-side tenant membership and cross-tenant denial tests; no portfolio or trading endpoints exposed.
- Required attributable correlation IDs for AI provider egress.
- Added a local-only Risk Gate web interaction and expanded non-execution tests.
- Added seven-workstream acceptance plan and controlled-pilot stop conditions.

## 0.8.2 — 2026-12-07

- Merged Stage 1 P0 security foundations: strict data-egress validation, AI Orchestrator egress enforcement, provider-neutral identity and tenant-membership contracts, authenticated approval workflow contracts, and protected-storage interfaces.
- Added security automation: Bandit, pip-audit, secret scanning, dependency license inventory and CycloneDX SBOM generation.
- CI evidence on the merged PR head: 219 passed, 2 skipped; optional portfolio optimizer: 6 passed; Security Checks workflow succeeded.
- Production adapters remain pending: real OIDC/JWKS, durable tenant membership and audit stores, cryptographic approval signer and replay store, KMS, encrypted database/backups, and complete outbound-route inventory.
- Live trading remains disabled; no production-readiness or profitability claim is made.

## 0.6.0 — 2026-12-06

- Completed capability-focused branch inventory and file-level review of the four source repositories.
- Added NEXORA-native verified instrument/venue registry; no unverified static instrument catalogue imported.
- Added pure RSS/Atom parsing and fail-closed calendar/event-risk decision contract; network fetching remains separate.
- Added equal-risk-contribution allocation with PSD validation and convergence verification.
- Added five mandate-aware portfolio profiles with visible suitability states; thresholds remain DESIGN-ONLY.
- Added optional CVXPY constrained minimum-variance optimizer with post-solver constraint verification.
- Added CSCV/PBO and Deflated Sharpe diagnostics with bounded, strict input validation.
- Added optional optimizer CI job while preserving a dependency-free base install.
- Recorded exact source refs, target files, source/target SHAs, branch decisions, rejection findings and remaining product backlog in `docs/FOUR_SOURCE_FILE_LEVEL_AUDIT_AND_TRANSFER_v0.6.0.md`.

## Limitations

This release is not production or regulatory certification. External identity/KYC, licensed market data, AI providers, broker services and production API infrastructure are not connected. The dashboard remains a prototype. Portfolio profiles and optimization are research/human-review foundations only; no investment edge or profitability is claimed. Live execution remains disabled.

## Unreleased — Phase 1 risk-state freshness and audit integrity

- Added a timestamp to RiskState snapshots and made PaperExecutionWorkflow reject missing, stale (>30 seconds) and future-dated risk state before approval or order creation.
- Bound the risk-state timestamp into the approval decision digest and persisted it in the SQLite risk-state store.
- Added append-only SQLite risk audit triggers and strict state/account/event/version validation.
- Added regression coverage for fresh/stale/future state, workflow rejection, version conflicts and audit UPDATE/DELETE attempts.
- These software controls do not establish independent risk-state sourcing or multi-asset risk sizing.

## Unreleased — Phase 3 PostgreSQL migration lifecycle

- Added a checksum-verified PostgreSQL migration runner with a session advisory lock, contiguous version checks, per-migration atomic transactions and drift rejection.
- The runner requires an autocommit schema-owner connection and refuses to silently adopt an existing schema without a migration ledger; existing deployments require a separately reviewed baseline process.
- Added real PostgreSQL 16 tests for clean installation, repeat application, checksum drift, untracked schema rejection, and fail-closed legacy backfills for entitlement retention and tenant territory.
- Added a live RLS negative-write test for tenant rate-limit rows.
- External staging role grants, vendor/legal backfills, TLS/CA verification, backup/restore and load/failover evidence remain open.

## Unreleased — Stage 5 tenant isolation, runtime permissions and audit integrity

- Merged PR #205 and #207: authenticated transaction-bound tenant context, database-verified HMAC assertions, tenant-registry forced RLS, narrowed worker/operations permissions, database-enforced outbox transitions and trigger-generated version-2 audit hashes.
- Added adversarial PostgreSQL 16 tests for every runtime role's private context access, direct audit mutation and sequence advancement, and attempts to assume the security-owner identity.
- Added an application-level PostgreSQL integration test using a distinct non-superuser API LOGIN and PostgresTenantDatabase; it verifies tenant isolation, signed-context tampering rejection and cross-tenant write denial.
- Stage 5 repository/CI engineering scope is now closed after PR #210/#211 exact-head checks and post-merge CI passed. Production KMS/HSM, LOGIN/IAM custody, TLS, external immutable audit anchoring, Staging and independent sign-offs remain outstanding.

## Unreleased — Stage 5 one-shot tenant context and runtime audit

- Added PostgreSQL migration 0024: transaction-level advisory-lock marker prevents replacing a signed tenant context in a READ ONLY transaction even after caller-controlled GUCs are cleared.
- Added PostgreSQL 16 negative test for attempted tenant/scope replacement in a READ ONLY transaction.
- Added LOGIN-based role-escalation denial tests for API, Worker and Operations identities.
- Added a read-only PostgreSQL catalog/ACL audit script and operator runbook covering forced RLS, runtime/security-owner roles, SECURITY DEFINER ACLs, private context storage, append-only audit/evidence and sequence privileges, and worker/operations column allow-lists.
- Added a non-superuser audit LOGIN integration test and drift-injection test proving the operator audit passes clean state and fails closed on an unsafe audit-table UPDATE grant.
- Final Stage 5 disposition: 9/9 repository acceptance groups have implementation/CI evidence. PR #211 exact head passed 7/7 checks; NEXORA CI reported 934 passed / 131 skipped; all five post-merge main workflows passed. Production external gates remain open.

