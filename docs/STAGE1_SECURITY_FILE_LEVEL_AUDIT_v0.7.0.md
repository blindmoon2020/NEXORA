# NEXORA — Stage 1 Cybersecurity & Data Protection File-Level Audit v0.7.0

**Review date:** 2026-12-06  
**Baseline:** NEXORA main after v0.6.0 source-transfer merge  
**Baseline commit:** `7c260898bbd7f3357c9e172b4d4fa0f1041025ab`  
**Status:** assessment only; no Stage 1 security remediation has been merged.

## 1. Executive conclusion

**Stage 1 status: NOT PRODUCTION READY.**

NEXORA has useful dependency-light security foundations: tenant equality checks, role/scope checks, an MFA flag for sensitive resources, a data-egress policy decision helper, a hash-chained SQLite decision ledger, versioned SQLite risk state, SQLite integrity-checked backup, and a hard denial of LIVE execution.

These are not yet production security controls. The critical gap is the missing trusted runtime boundary: no production identity provider or token verification, no deployed authenticated API, no enforceable tenant context, no end-to-end data-egress gate before external model/vendor calls, no authenticated human approval record, and no production key/secret management. Several controls are caller-supplied booleans and can be forged by any code path that constructs the dataclasses directly.

The dashboard is a static prototype. No production API server, identity provider, AI vendor adapter, market-data subscription or broker connection is currently evidenced in this repository. This limits current external exposure, but **customer data must not be onboarded or sent to external AI/vendor providers** until the P0 controls are implemented and independently tested.

## 2. Scope and method

Reviewed the current main-branch files that implement or claim to support:
- identity, principal and tenant authorization;
- data classification, external processing and AI-provider policy;
- KYC/onboarding and human approval;
- audit and decision persistence;
- risk-state persistence, paper execution and accounting;
- backup/restore;
- provider boundaries;
- static web experience;
- CI, package dependencies and repository security configuration;
- corresponding security and integration tests.

File hashes below identify the exact reviewed main-branch file versions. A missing-file result means the named path was not found in the repository at this review point. GitHub organization/repository security settings such as branch protection, secret scanning and private vulnerability reporting were not readable through the available repository actions; their status is **UNVERIFIED**, not disabled.

## 3. File-by-file audit register

### A. Identity, access and data egress

| File / SHA | What exists | Findings | Assessment |
|---|---|---|---|
| `src/nexora/platform_foundation.py` — `8d1588bd5c4fa01fb8d97589df61965767694bf1` | `Principal`, `Resource`, `AccessPolicy`, onboarding, suitability, entitlement, limiter, circuit state, decision control and API envelope contracts | `Principal` is caller-constructed; no OIDC/JWT signature, issuer, audience, expiry, nonce or revocation verification. Tenant isolation is a string equality check, not an authenticated tenant claim or database-level isolation. Role/scope sets are not validated. MFA is a boolean with no proof or freshness. KYC checks are booleans; missing KYB/UBO/PEP/adverse media/ongoing monitoring and evidence references. A rejected onboarding case can be approved later because state transitions are not enforced. `ControlledDecision` accepts a plain-text approver and caller-supplied booleans. `CircuitState` is not thread-safe and allows all requests after cooldown until a success resets it (no single half-open probe). Sliding-window limiting is process-local. API envelopes are contracts only; no API server is present. | **CRITICAL — prototype boundary only** |
| `src/nexora/security/data_policy.py` — `4721910d25ecf744dab315a5ea321b8e4e6c491e` | Data classifications, external destinations, egress decision helper and access-audit event shape | No strict runtime type validation for enum and boolean fields. Truthy strings such as `"false"` can satisfy approval flags. `AccessAuditEvent` is only a dataclass; no durable access/egress event writer uses it. No tenant, provider contract/version, retention evidence reference or cryptographic deletion proof. Policy helper does not itself de-identify, encrypt or enforce vendor deletion. | **CRITICAL — decision helper, not enforcement** |
| `src/nexora/ai/contracts.py` — `5a94a19eb0e7f508c67cb571677b5e4654f4b92b` | Vendor-neutral request/response and adapter Protocol | Model request has no tenant ID, data-owner, purpose authorization, retention class, data lineage, redaction status or size/token limit. AI `DataClassification` is a separate enum from `security.data_policy.DataClassification`; no canonical mapping or shared policy contract exists. | **HIGH — classification boundary incomplete** |
| `src/nexora/ai/orchestrator.py` — `b4e0071bb2343a49eba9008374c66a6caab6ddfc` | Provider allowlist, maximum external classification, provider identity check and exception-message redaction | Does not call `evaluate_data_egress`; therefore customer/security approval, DPA, de-identification, no-retention and deletion controls are not enforced in the actual model call path. No per-provider retention policy, timeout, request-size cap, rate/cost budget, output schema, durable audit or tenant isolation. Providers are interfaces/fakes, not connected vendors. | **CRITICAL — no customer data to external models** |
| `src/nexora/ai/__init__.py` — `f6cc70075f3a51bc08a2115804e823910b9256be` | Exports model contracts and orchestrator | No security control; exports do not imply provider integration. | **INFO** |
| `src/nexora/security/__init__.py` | Not found at this path | Security package currently relies on namespace-package behavior; no centralized security API or policy export boundary. | **LOW** |

### B. Decision audit, persistence and recovery

| File / SHA | What exists | Findings | Assessment |
|---|---|---|---|
| `src/nexora/governance/decision_ledger.py` — `1ff06f7730be7f5af4af132c5323a31e061948d4` | SQLite WAL, `BEGIN IMMEDIATE`, idempotent decision IDs and SHA-256 hash chain with `verify()` | Good prototype integrity control, but local DB only; no encryption, tenant/actor columns, access control, external/WORM anchoring or key-backed signatures. A privileged attacker who can rewrite the DB can recompute the entire chain. Payload has no schema/redaction policy and may persist sensitive data. Single-writer operational model. | **HIGH — not production audit storage** |
| `src/nexora/risk/sqlite_state.py` — `0dd97d8ea130fcba379635b410df5020205e41e1` | SQLite WAL, transactional snapshot and version-conflict rejection | No encryption at rest or tenant boundary. Input validation for account ID, event and expected version is incomplete. Audit rows are not protected by database triggers against update/delete and have no hash chain. Local SQLite is not a distributed multi-worker risk-state service. | **HIGH** |
| `src/nexora/storage/backup.py` — `c81fabf85ed8f6c57cc4480db97df86d99555e34` | SQLite online backup and `PRAGMA integrity_check` | Backup is plaintext; destination is opened/overwritten if it already exists; no encryption, access-mode hardening, key management, retention policy, immutable copy, restore orchestration or recovery-point evidence. | **HIGH** |
| `src/nexora/execution/sqlite_accounting.py` — `7ea3b0803205e247f1ec83efe901f1b3f8c38cb0` | Fill, accounting state and audit digest written in one SQLite transaction; duplicate fill handling | Local unencrypted database, no tenant/account isolation or actor identity. Audit digest is a hash of the fill payload, not a chained/externally anchored audit log. Initial cash is coerced with `float()` without strict finite/type checks. No secure key or retention lifecycle. | **HIGH** |
| `src/nexora/execution/sqlite_ledger.py` — `940394e9559ad641db653f56de499c645defa448` | SQLite WAL, foreign keys, order persistence, idempotent fill replay and conflicting duplicate detection | No tenant/account boundary, encryption, authenticated order actor or append-only order audit. New-order validation does not reject all boolean-as-number and malformed runtime types. Local file DB is not a production multi-tenant execution store. | **HIGH** |
| `src/nexora/execution/orders.py` — `ad49c12d12072ceac769bed6a7f26655e287cddc` | Immutable order/fill lifecycle, monotonic timestamp, duplicate ID and overfill checks | Dataclasses have no complete `__post_init__` validation. Boolean values can pass finite numeric checks. State transition validation is concentrated in `apply_fill`; invalid objects can be constructed before reaching it. | **MEDIUM** |
| `src/nexora/execution/reconcile.py` — `a40cff96e4b0ae3f5b48a1f04e7db090f984707b` | Fail-closed cash/position comparison | Good deterministic control; strict numeric type and boolean rejection are incomplete. No external custodian/broker statement source is connected. | **MEDIUM — paper data only** |

### C. Execution approval and risk boundary

| File / SHA | What exists | Findings | Assessment |
|---|---|---|---|
| `src/nexora/execution/policy.py` — `17ff939855f1794bf5c24d88c13393a0ba729d2b` | LIVE mode always raises; PAPER only is supported | Strong fail-closed prototype control. It is a library guard, not a deployment-level kill switch or broker permission boundary. | **GOOD FOUNDATION** |
| `src/nexora/execution/workflow.py` — `78a4b25d59ffedba481a8a20decc0722f95a6538` | RiskGate check, human approval gate and paper ledger creation | `human_approved: bool` is caller-controlled. No authenticated actor ID, MFA event, approval scope, approval timestamp, signed approval record or separate approver authorization. The workflow does not persist the rejected/pending decision in an access/approval audit ledger. | **CRITICAL — no sensitive approval in production** |
| `src/nexora/risk/gate.py` — `721259863008831f5d2e365a4eccda051e046f60` | Pre-trade risk checks, kill switch, loss/drawdown/trade/position limits and sizing | Good fail-closed decision primitive. It has no authenticated account/tenant identity, no signed state snapshot and no durable decision evidence by itself. Numeric coercion can accept booleans/strings or raise type errors for malformed values. It is not a production authorization boundary. | **HIGH** |
| `src/nexora/risk/models.py` — `2f39d9cbfdf927ba736a0c087f3cf5acef788161` | Risk limits and state dataclasses | `_finite_positive` does not explicitly reject booleans or enforce numeric types. RiskState validates trade/position counts but not all P&L/baseline types, finite values or kill-switch reason. | **MEDIUM** |

### D. Data provider boundary and external services

| File / SHA | What exists | Findings | Assessment |
|---|---|---|---|
| `src/nexora/data/gateway.py` — `a3b813f12e8dc31d5345b86f2abc30edaffcf14c` | Provider Protocol, requested-range check, freshness and quality gate | No direct entitlement check in the fetch path; no tenant/provider credential boundary, timeout/cancellation or durable access audit. Runtime type checks for timestamps/provider rows are incomplete. | **HIGH before live provider connection** |
| `src/nexora/data/providers.py` — `fb9e12de500a80cd944d4550b84de07f30654e4b` | Explicit provider allowlist, priority failover, timestamp/freshness checks and provenance | No concrete vendor credentials or network clients are present, which is currently safer. Entitlement, contract scope, redistribution rights, tenant context, provider timeout and durable audit are not enforced here. | **MEDIUM — adapter foundation only** |
| `tests/test_provider_ai_integration.py` — `811b77c26997f688dce48f0658eca0766907cd0b` | Fake quote/model adapters, provider allowlist, stale/future quote and default confidential-data block tests | No real vendor integration, data-egress integration, tenant leakage, timeout, prompt injection, request minimization, DPA/retention or deletion tests. Only default PUBLIC model policy is tested for confidential rejection. | **TEST COVERAGE GAP** |

### E. Web interface and deployment surface

| File / SHA | What exists | Findings | Assessment |
|---|---|---|---|
| `web/index.html` — `45e12f0fa5b3605d21589a853a5669ef0ee95297` | Static Persian RTL dashboard prototype with no-data disclosures | No authentication, session, API server or backend authorization. Static profile label “مدیر” is not a verified user. Static “Risk Gate Fail-closed” status is not connected to a live control result. No CSP/security headers can be verified from this static file. | **NOT A PRODUCTION CLIENT** |
| `web/app.js` — `402a857ab798f98fd4b58430e1e5bb7801835956` | Menu and navigation behavior only | No network calls or credential handling; low current attack surface. No authentication or security enforcement. | **PROTOTYPE ONLY** |
| `web/styles.css` — `0ca2951845309cacb7670b8f77659fbecda98dc7` | Responsive visual styles and reduced-motion support | Presentation only; security headers and deployment configuration are outside this file. | **PROTOTYPE ONLY** |

### F. Build, dependency and repository security

| File / SHA | What exists | Findings | Assessment |
|---|---|---|---|
| `.github/workflows/ci.yml` — `bee16af0aa277bde24b5c98a58fe9e768a2e9fdc` | Python 3.12 test job and optional Python 3.11 CVXPY test job; read-only contents permission | No SAST, secret scanning, dependency vulnerability scan, SBOM, CodeQL, license scan, artifact attestation or security-specific regression job. GitHub Actions use mutable major-version tags rather than immutable commit SHAs. No timeout/concurrency policy. Branch-protection requirements were not verified. | **HIGH — CI is test CI, not security CI** |
| `pyproject.toml` — `cf038a46b09891743fe19344b75e4b7ebaa842ee` | Minimal base dependencies; pytest dev extra; optional CVXPY extra | No lockfile or complete dependency/SBOM inventory. Optional solver dependency is a broad range and must be pinned/inventoried for production. No runtime identity, crypto, secrets or web framework dependency is installed. | **MEDIUM** |
| `src/nexora/__init__.py` — `c46112402b9796be95e59d62c6e0b71aa740fbb7` | Package version constant | Reports `0.1.1` while `pyproject.toml` reports `0.6.0`; release metadata is inconsistent. | **LOW — release integrity** |
| Root `.gitignore` | Not found | No repository-level ignore policy was found for local databases, backups, environment files, caches, build artifacts and local secrets. | **HIGH before credentials/local data** |
| Root `SECURITY.md` | Not found | No published vulnerability reporting and coordinated-disclosure process was found. | **MEDIUM** |
| Root `.env.example` | Not found | No documented safe environment-variable contract; do not commit real credentials. | **MEDIUM** |
| `.github/dependabot.yml` | Not found | No automated dependency update configuration was found. | **MEDIUM** |
| `.github/workflows/codeql.yml` | Not found | No CodeQL/SAST workflow was found. | **HIGH** |

### G. Tests and security documentation

| File / SHA | Coverage | Gap |
|---|---|---|
| `tests/test_security_data_policy.py` — `6f35124907ea234e3ce4a1559acd89c66e195582` | Public/internal/restricted/confidential policy examples and AccessAuditEvent field validation | No wrong-type/truthy-string tests, no policy-to-AI integration, no actual de-identification/deletion or durable audit test. |
| `tests/test_eight_stage_foundation.py` — `acaca60d2ab599864bc199001c63f5caec1d34ad` | Basic tenant/MFA/session, onboarding, suitability, entitlement, limiter, circuit, decision and API contract paths | Primarily happy-path coverage; no forged Principal, state-transition abuse, concurrency, malformed-type, revoked-session or half-open circuit tests. |
| `tests/test_paper_execution_workflow.py` — `69163421eacf6d9b5ffe4ba526b1ba82b4b02f43` | Risk rejection, boolean human approval and LIVE denial | Does not test authenticated approval identity, MFA, approval scope, replay, revocation or durable approval evidence. |
| `tests/test_operational_hardening.py` — `0997eb0428603b201a41c04765b002a91ffd69e2` | SQLite accounting, decision hash chain and backup integrity | No encrypted-at-rest, file permission, tamper rewrite, backup overwrite, retention or restore-drill security tests. |
| `tests/test_integration_hardening.py` — `1eea412fdc2ccff3ce11c632dd14eecd92bba96d` | Data freshness, source provenance, risk-state versioning and paper ledger replay | No cross-tenant access or credential/data-egress test. |
| `docs/SECURITY_DATA_EGRESS_v0.5.3.md` — `7e09468ad73601c8a841624b01225519d4a18df7` | Explicitly documents the data-egress policy boundary | Correctly states that the helper does not anonymize, verify contracts, encrypt payloads, enforce vendor deletion or store an immutable audit log. This remains true in the current implementation. |

## 4. Consolidated findings and priority

| ID | Severity | Finding | Production consequence |
|---|---|---|---|
| S1-01 | **P0 Critical** | No production IdP/token verification; Principal is caller-constructible | No trusted user or tenant identity boundary |
| S1-02 | **P0 Critical** | Data-egress policy is not enforced in the actual AI/provider call path | Sensitive customer content could be sent externally if an adapter is connected without a new gate |
| S1-03 | **P0 Critical** | Human approval is a Boolean/string, not an authenticated, MFA-backed approval record | Sensitive actions can be approved by an untrusted caller |
| S1-04 | **P0 Critical** | No production API/authenticated backend; dashboard is static | No production user access control or secure server boundary |
| S1-05 | **P0 Critical** | No KMS/secrets manager, encryption-at-rest policy or encrypted backup lifecycle | Sensitive state/credentials cannot be safely stored operationally |
| S1-06 | **P0 Critical** | No repository secret scanning, SAST/CodeQL, dependency scan or SBOM CI | Credential and dependency risk is not continuously detected |
| S1-07 | **P1 High** | Access/egress audit event is not persisted; local hash chain has no external anchor | Audit completeness and tamper resistance are insufficient for institutional use |
| S1-08 | **P1 High** | SQLite state/ledger stores have no tenant partition, encryption or production access policy | Local prototype storage is not a multi-tenant production database |
| S1-09 | **P1 High** | KYC/KYB is only a checklist of booleans; no provider evidence, UBO/PEP/adverse media or ongoing screening | Onboarding is not a compliance service |
| S1-10 | **P1 High** | Type validation and state transitions are incomplete in access, egress, approval and persistence models | Invalid or truthy-string inputs can bypass or crash policy paths |
| S1-11 | **P1 High** | Circuit breaker has no half-open single-probe state; rate limiter is process-local | Multi-worker production resilience is not assured |
| S1-12 | **P2 Medium** | No SECURITY.md, safe environment template or dependency automation; package version mismatch | Operational security and release governance are incomplete |

## 5. Required target architecture for Stage 1

### 5.1 Trusted identity and tenant boundary

- Use a production Identity Provider via OIDC/OAuth2; do not trust a caller-created `Principal`.
- Verify token signature, issuer, audience, expiry, not-before, nonce/authorized party and key rotation.
- Bind tenant ID and roles/scopes only from verified claims or a server-side membership lookup; never trust tenant ID from request JSON.
- Enforce least privilege with RBAC plus resource/tenant-aware ABAC; MFA/passkeys and recent re-authentication for privileged actions.
- Support session revocation, secure HttpOnly/Secure/SameSite cookies, CSRF protection, strict CORS allowlist and API rate limiting.

### 5.2 Enforced data-egress gateway

- Replace duplicate classification enums with one canonical policy model.
- Require a server-created context containing tenant, owner, purpose, destination, provider, data classes, license scope, retention policy and approval evidence.
- Call the gate immediately before every external model/vendor request; default deny.
- For confidential data, use a verified de-identification pipeline, DPA/no-retention terms, deletion evidence and a tested redaction policy; a Boolean flag is not proof.
- Record every allow/deny event with actor, tenant, provider, policy version, purpose, data classification and timestamp in durable audit storage.
- Add canary-data tests to prove that sensitive values never appear in outbound payloads, logs or provider error messages.

### 5.3 Authenticated human approval and audit

- Replace Boolean approval with a server-issued approval record: actor subject, tenant, role, MFA/re-authentication event, action scope, decision ID, reason, timestamp, expiry and immutable payload hash.
- Enforce separation of duties where required; an AI agent or caller must not self-approve.
- Link Risk Gate decision, human approval, paper order, fill, accounting and reconciliation to one traceable decision chain.
- Keep live execution disabled. A future LIVE request requires a separate independent release gate.

### 5.4 Secrets, encryption and storage

- Use a managed secrets manager and KMS; never place API keys or encryption keys in source code, environment files committed to Git, logs or SQLite payloads.
- Encrypt data in transit and at rest; use envelope encryption and key rotation.
- Restrict local SQLite files to development/test only. Select an operational database with tenant isolation, backup encryption and audited access before customer data.
- Encrypt backups, define retention, prevent accidental overwrite, store immutable copies and test restore/RTO/RPO.

### 5.5 Secure delivery pipeline

- Add repository secret scanning, CodeQL/SAST, dependency and license scanning, SBOM generation and vulnerability policy.
- Pin GitHub Actions to immutable commit SHAs; use least-privilege job permissions, timeouts and concurrency controls.
- Add security regression tests for IDOR/cross-tenant access, token forgery/expiry/revocation, MFA bypass, egress bypass, prompt injection, secret/log leakage, SSRF, replay and backup/restore.
- Verify branch protection, required reviews, required checks and secret scanning in GitHub repository settings; these settings were not verifiable in this audit.

## 6. Implementation order and exit criteria

### P0-A — Identity and tenant trust
**Exit:** no request can construct or override a trusted principal; cross-tenant negative tests pass at API and database layers; expired/revoked/forged tokens fail; MFA is enforced for privileged actions.

### P0-B — Data egress enforcement
**Exit:** every external AI/vendor adapter is wrapped by the same canonical gate; confidential/restricted test canaries cannot leave without all required controls; deny/allow decisions are durably audited; provider-specific retention and deletion evidence is recorded.

### P0-C — Human approval and audit
**Exit:** Boolean approvals are removed from sensitive workflow APIs; approval is tied to verified actor, tenant, MFA, scope and decision hash; replay and self-approval tests fail safely; audit chain is verified and externally anchored.

### P0-D — Secrets, encryption and secure storage
**Exit:** secrets manager/KMS selected and configured; encryption in transit/at rest tested; database access is tenant-scoped; encrypted backup/restore drills pass; repository-wide secret scan has no unresolved findings.

### P0-E — Security CI and deployment boundary
**Exit:** SAST, secret, dependency, license and SBOM jobs are required checks; actions are SHA-pinned; security headers/CSP, API auth, CORS, CSRF, rate limits and logging redaction are tested; deployment threat model and incident runbooks are approved.

**Stage 1 is COMPLETE only after all P0 gates pass, independent security review and penetration test findings are resolved, and an authorized reviewer signs the evidence package.**

## 7. Immediate operating restrictions

Until Stage 1 remediation and independent sign-off:
- Do not onboard real customers or store real customer KYC/portfolio information.
- Do not connect external AI providers with customer, internal, restricted or confidential content.
- Do not store production credentials or encryption keys in the repository or local SQLite files.
- Do not enable live execution or connect a live broker.
- Keep the dashboard explicitly labeled as a prototype and do not present its static status indicators as proof of live controls.

## 8. Audit disposition

This document records the current-code assessment only. It does not implement remediation and is not a penetration-test certificate, legal opinion or production security approval. The next implementation should be a dedicated P0 identity/data-egress branch after the product owner approves the architecture and provider-selection boundary.

**Stage 1 assessment result: NOT PRODUCTION READY — P0 remediation required.**
