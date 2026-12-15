# Stage 6 — Priority 1 Cybersecurity & Client Data Protection Audit

**Status:** PARTIAL FILE-LEVEL REVIEW COMPLETE; remediation and independent acceptance OPEN.  
**Audit date:** 2026-12-13  
**Audited base:** `main` at `b6d37465790103c15d50ee67d566a9cd8d177963`  
**Scope reviewed:** security policy, API boundary/security primitives, identity/OIDC interfaces, data classification and egress gate, AI orchestration call path, security workflows and focused tests.  
**Important:** this report records evidence and decisions. It does not certify production security or 99% completion.

## 1. Executive outcome

Priority 1 is **NOT ACCEPTED** yet. The codebase contains meaningful security controls (JWT/JWKS verification, server-derived tenant membership, request hardening, tenant rate limiting, data classification, fail-closed egress gating and CI security scans). However, the source review found unresolved trust/provenance and durability requirements that must be closed before customer data or restricted data can be sent to external processors.

No production secrets, customer/KYC data, paid service, live broker connection or Live Trading was used during this review.

## 2. File inventory reviewed

### Source
- `src/nexora/api/app.py`
- `src/nexora/api_security.py`
- `src/nexora/api_rate_limit_postgres.py`
- `src/nexora/security/approval.py`
- `src/nexora/security/data_policy.py`
- `src/nexora/security/egress.py`
- `src/nexora/security/identity.py`
- `src/nexora/security/oidc.py`
- `src/nexora/security/tenant_context.py`
- `src/nexora/ai/orchestrator.py`

### Tests
- `tests/test_api_security.py`
- `tests/test_security_identity.py`
- `tests/test_oidc_jwt_verifier.py`
- `tests/test_tenant_context.py`
- `tests/test_security_data_policy.py`
- `tests/test_security_egress.py`

### Governance / CI
- `SECURITY.md`
- `.github/workflows/security.yml`
- `.github/workflows/oidc-verification.yml`
- `docs/API_SECURITY_CONTRACT_v0.9.0.md`
- `docs/PHASE8_API_SECURITY_IMPLEMENTATION.md`
- `pyproject.toml`

This is a focused Priority 1 slice, not yet every one of the 326 repository files. Shared tenant/authentication files also feed Priority 2 and 5 and will be re-audited in those sections.

## 3. Findings and decisions

### P1-F-001 — Egress authorization context has caller-controlled approval booleans
- **Severity:** HIGH
- **Evidence:** `DataEgressContext` accepts booleans such as `licensed_for_use`, `customer_approved`, `security_approved`, `nda_or_dpa`, `deidentified`, `no_retention_contract`, and `deletion_verified`. `evaluate_data_egress()` bases authorization directly on those fields. `MultiModelOrchestrator.review()` receives the context as a caller-supplied argument and forwards it to `EgressGateway`.
- **Risk:** A caller that can construct an arbitrary context can assert approvals and controls without evidence that they came from the entitlement, consent, security approval, or vendor-contract systems. The current model validates boolean types, not the provenance or authority of each approval.
- **Decision:** **FIX before external restricted/client-data processing.** Replace caller-asserted approval flags with trusted, tenant-scoped evidence references/resolvers (for example signed/verified approval IDs and current entitlement records). Fail closed on missing, expired, revoked, mismatched-tenant, or unverifiable evidence. Keep public-data paths license-bound.
- **Required tests:** forged caller flags; wrong tenant; expired/revoked approval; mismatched provider/purpose/classification; replayed approval; resolver outage; missing evidence. Prove no adapter receives request content when any check fails.

### P1-F-002 — Durable egress audit is a protocol contract, not yet evidenced as a production adapter
- **Severity:** HIGH
- **Evidence:** `EgressAuditSink` is a Protocol. The focused egress tests use an in-memory `MemoryAudit` test double. The reviewed source inventory shows no clearly identified concrete persistent egress-audit adapter wired into the production composition root.
- **Risk:** The docstring promises a durable immutable append before transmission, but a protocol and in-memory test double do not prove durable persistence, tenant isolation, append-only enforcement, tamper evidence, or crash consistency.
- **Decision:** **FIX / DEFER production acceptance.** Implement and wire a PostgreSQL-backed append-only egress audit adapter (or explicitly documented equivalent), with transaction semantics that ensure the outbound adapter is never called unless the audit append commits. Enforce database permissions/RLS and immutable transition rules; avoid storing raw prompts or sensitive payloads in the audit record.
- **Required tests:** PostgreSQL 16 integration; audit insert commit before provider invocation; transaction rollback; connection loss; permission denied; cross-tenant read/write; duplicate request ID; concurrent append; crash immediately before/after commit; tamper/delete denied by database role.

### P1-F-003 — Restricted data policy permits external processing without the confidential-data minimization controls
- **Severity:** HIGH (policy decision)
- **Evidence:** `evaluate_data_egress()` requires customer/security approvals and NDA/DPA for RESTRICTED data, but returns allowed without requiring de-identification, no-retention contract, and verified deletion. The test `test_restricted_data_requires_explicit_customer_and_security_approval` explicitly expects this path to be allowed with those three controls false.
- **Risk:** If RESTRICTED includes identifiable client, KYC, account, or portfolio data, explicit approval and an NDA/DPA alone may be insufficient to minimize exposure and retention risk.
- **Decision:** **CHANGE POLICY TO DEFAULT-DENY pending classification policy owner approval.** Before restricted data may leave NEXORA, require a documented data-category matrix and evidence-backed minimum safeguards. For client-identifying or KYC content, require de-identification/pseudonymization and verified no-retention/deletion controls unless a documented legal exception is approved. No production external transfer until the policy is ratified.
- **Required tests:** each restricted data subtype; direct identifiers and quasi-identifiers; incomplete de-identification; provider retention enabled/unknown; deletion unverified; jurisdictional restriction; documented exception expiry and revocation.

### P1-F-004 — Security response policy requires private vulnerability reporting but enabled state is unverified
- **Severity:** MEDIUM (operational)
- **Evidence:** `SECURITY.md` directs reporters to GitHub private vulnerability reporting and says to enable it/configure a security contact before onboarding external users. The GitHub repository configuration state was not verified in this audit.
- **Risk:** Researchers may be forced to disclose vulnerabilities publicly if private reporting is not enabled.
- **Decision:** **DEFER external onboarding.** Verify GitHub private vulnerability reporting, security contact, access restrictions, incident owner and disclosure SLA in repository settings.
- **Required evidence:** settings screenshot/export or API evidence; test report intake workflow without exposing a real vulnerability.

### P1-F-005 — API security controls are implemented but production edge/observability controls are external
- **Severity:** HIGH (production gate; not a confirmed source defect)
- **Evidence:** `docs/API_SECURITY_CONTRACT_v0.9.0.md` and `SECURITY.md` identify TLS termination/HSTS, bounded worker pools, shared rate limiting, centralized redacted logs, monitoring/alerting, incident response, and a real OIDC/JWKS deployment as deployment requirements. Current API contract explicitly says it is not a production deployment.
- **Risk:** Application-level response headers and unit tests cannot establish safe TLS termination, request framing at ingress, DDoS controls, secret rotation, operational monitoring or incident response.
- **Decision:** **DEFER production/customer data acceptance** until a persistent Staging environment and independent Security review verify these controls. Do not mark the application production-ready from source tests alone.

### P1-F-006 — Identity verification does not yet evidence token revocation/session invalidation
- **Severity:** MEDIUM/HIGH (Priority 2 cross-reference)
- **Evidence:** `VerifiedTokenClaims` requires `token_id` (jti), and `AuthenticationBoundary` validates it is non-empty, but the reviewed boundary does not consult a revocation/session store after cryptographic validation.
- **Risk:** A stolen but unexpired token may remain usable until expiry after account disablement, credential compromise or administrator revocation, unless the upstream IdP invalidates it and all verifiers enforce that state.
- **Decision:** **TRANSFER to Priority 2.** Define short-lived access-token policy and a tenant-aware revocation/session invalidation design; verify account suspension, logout, compromised session, key rotation and emergency revocation behavior. This is not a confirmed exploit if the IdP guarantees equivalent enforcement; that guarantee is currently unverified.

## 4. Strengths confirmed in source

- JWT verifier restricts algorithms to explicitly allowed asymmetric RS256/ES256, uses a JWKS resolver, validates issuer/audience and required claims, and enforces token age/time constraints.
- Tenant roles/scopes are resolved from server-side membership storage rather than accepted from client claims.
- API response includes restrictive headers and no-store behavior; request-size and transfer-encoding checks are present.
- Multi-worker rate limiting requires a shared store when configured; PostgreSQL store uses an atomic upsert and database clock.
- Egress gate attempts audit append before allowing external AI processing and fails closed if append raises.
- Security workflow runs pytest, Bandit, pip-audit, secret scan, license inventory and CycloneDX SBOM generation.
- Dedicated OIDC workflow installs the optional OIDC dependency and runs cryptographic JWT tests.

These are implementation strengths, not proof of correct production wiring or independent security assurance.

## 5. Existing tests and evidence status

The repository has focused tests for API request hardening, tenant rate limiting, OIDC signature/issuer/audience/time rejection, tenant-context HMAC, data-egress policy and egress fail-closed behavior.

The merged Stage 6 opening PR #213 had **7/7 GitHub Actions workflows successful on its exact PR head**. This verifies the documentation-only audit-register PR, not the complete Priority 1 test matrix.

After the Stage 6 merge, the following Actions runs were observed on main commit `b6d37465790103c15d50ee67d566a9cd8d177963`:
- NEXORA CI — success
- NEXORA Security Checks — success
- NEXORA OIDC JWT Verification — success
- PostgreSQL 16 Integration — success
- NEXORA PostgreSQL Integration — still running at last observation

No local test run or independent penetration test is claimed in this report. Existing CI success does not close the new evidence gaps above.

## 6. Remediation plan (Priority 1)

1. Define trusted evidence contracts for licensing, customer consent, security approval, vendor DPA/retention and de-identification.
2. Implement a durable PostgreSQL egress-audit adapter and wire it in the composition root.
3. Amend restricted-data policy to default-deny until the data category and exception matrix is approved.
4. Add real PostgreSQL and adversarial tests listed under P1-F-001 through P1-F-003.
5. Verify GitHub private vulnerability reporting and security contact.
6. Establish Staging ingress/TLS/observability/secret lifecycle evidence and independent Security review.
7. Re-run all affected Priority 1/2/5 regressions and full repository CI on exact PR head.

## 7. Acceptance gates

Priority 1 remains **NOT ACCEPTED** until:
- No untrusted caller can self-assert approvals or licensing evidence.
- Every outbound external AI/vendor transmission is preceded by a committed, tenant-scoped, append-only audit record.
- Restricted/client/KYC data is denied by default unless all approved category-specific controls and verified evidence are present.
- Security scans and all relevant tests pass with skipped tests listed separately.
- Production edge controls, secrets/KMS ownership, observability and incident response are independently evidenced in Staging.
- Independent Security review signs off.

A 99% score is not assigned yet: file inventory and the full test/acceptance denominator are still being reconciled across all Priorities 1–8.

---
**Last updated:** 2026-12-13.


## Superseding source recheck — 2026-12-15

The current-main implementation materially supersedes parts of the 2026-12-13 findings:

- **P1-F-001 — Partially closed in repository scope:** `evaluate_data_egress()` now denies every non-public external destination regardless of caller-supplied approval booleans. `EgressGateway` also requires a trusted `EgressApprovalVerifier` even for PUBLIC external-AI use; missing, false or throwing verifier fails closed and is durably audited before any adapter call. Public-data license entitlement still requires a production trusted verifier and source-specific rights evidence.
- **P1-F-002 — Repository adapter/test gap closed; production composition remains open:** `PostgresEgressAuditSink` exists and authenticates a tenant transaction before insert. PostgreSQL integration tests verify tenant isolation, append-only UPDATE/DELETE/TRUNCATE denial and persistence under a non-owner runtime role. The AI orchestrator requires an `EgressGateway`, but no production composition wiring or production-grade trusted approval verifier has been evidenced. No external AI route is enabled by this audit.
- **P1-F-003 — Repository default-deny is stronger than the old policy finding:** all non-public external processing (INTERNAL, RESTRICTED and CONFIDENTIAL) is denied pending trusted approval provenance; caller booleans cannot authorize it. This is a safe interim gate, not a production exception/approval process.
- **P1-F-004 — Still unverified:** GitHub private vulnerability reporting and incident intake configuration must be checked in repository settings before external onboarding.
- **P1-F-005 — Still open external gate:** TLS ingress, HSTS, DDoS controls, deployed OIDC, observability, incident response and persistent Staging require operational evidence.
- **P1-F-006 — Authentication source implementation is present:** `AuthenticationBoundary` requires a revocation store and checks issuer-scoped `jti` on every authentication. A PostgreSQL membership/revocation store and real PostgreSQL integration tests exist. Actual production IdP configuration, session/logout event propagation, revocation SLA, privileged MFA policy and independent review remain open.

P1 remains NOT ACCEPTED for production/customer data until the production composition, trusted entitlement/approval verifier, actual identity provider, settings, Staging edge controls and independent Security sign-off are demonstrated.
