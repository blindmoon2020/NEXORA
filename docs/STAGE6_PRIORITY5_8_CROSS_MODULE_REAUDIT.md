# Stage 6 — Priority 5–8 Cross-Module File Re-audit

**Status:** Focused re-audit completed for key trust, persistence, execution and recovery files; full repository-wide disposition remains in progress.  
**Audit date:** 2026-12-13  
**Base:** `main` at `b6d37465790103c15d50ee67d566a9cd8d177963`  
**Scope:** Priority 5 tenant isolation/audit integrity; Priority 6 portfolio/execution/accounting; Priority 7 independent Risk Gate/human approval; Priority 8 backup/encryption/recovery.

## 1. Priority 5 — Tenant Isolation & Audit Integrity

### Files inspected
- `src/nexora/security/tenant_context.py`
- `db/postgresql/0021_authenticated_tenant_context.sql`
- `db/postgresql/0023_stage5_tenant_context_hardening.sql`
- `src/nexora/api_rate_limit_postgres.py`
- `tests/test_tenant_context.py`
- Stage 5 closure and runtime security records.

### Confirmed strengths
- Tenant context HMAC uses a minimum 32-byte key and binds tenant, subject, scopes, backend PID, transaction ID, issue time, nonce and key ID.
- Database migrations establish NOLOGIN/NOBYPASSRLS roles and protected context/key schemas.
- Signed transaction-bound context is verified in the database; the legacy caller-mutable tenant GUC is not trusted.
- PostgreSQL quota updates use atomic UPSERT and database clock.

### Findings
- **P5-F-001 — Production secret custody is not evidenced (HIGH, external gate):** HMAC key provisioning is intentionally out-of-band; no production KMS/HSM or independent custody evidence is configured. **Decision: DEFER production acceptance; retain provider-neutral secret injection.**
- **P5-F-002 — Runtime role grants and deployment identity lifecycle need Staging proof (HIGH, external gate):** SQL defines least-privilege roles, but actual LOGIN identities, grants, pooler behavior, rotation, revocation and runtime process wiring must be proven in a persistent environment. **Decision: DEFER; require role-by-role grant audit and negative tests under actual runtime roles.**
- **P5-F-003 — Off-database immutable audit anchoring is not established (HIGH, external gate):** database audit integrity does not by itself prevent a privileged database administrator from rewriting all local evidence. **Decision: DEFER production acceptance until independent external anchoring/WORM evidence and restore verification exist.**

**Priority 5 status:** repository implementation/CI scope documented closed in Stage 5; independent operational/security acceptance remains OPEN. This re-audit does not revoke the scoped Stage 5 milestone.

## 2. Priority 6 — Portfolio, Execution & Accounting

### Files inspected
- `src/nexora/portfolio/risk_gate.py`
- `src/nexora/portfolio/postgres_store.py`
- `src/nexora/execution/postgres_store.py`
- `src/nexora/execution/postgres_approval.py`
- `src/nexora/execution/workflow.py` (cross-referenced in prior file-level audit)
- `docs/PRIORITY6_FILE_LEVEL_AUDIT_2026-12-09.md`

### Confirmed strengths
- PostgreSQL paper order store consumes approval and creates a paper order in one tenant-scoped transaction.
- Approval subject digest binds tenant, portfolio, instrument, risk decision hash and action scope.
- PostgreSQL stores use tenant-scoped database abstraction and versioned records.
- Prior merged tests cover order lifecycle, fill accounting, outbox/inbox, Decimal reconciliation and concurrency cases.

### Findings
- **P6-F-001 — Legacy SQLite workflow remains a distinct application path (HIGH):** prior file-level audit records `PaperExecutionWorkflow` requiring `SQLitePaperLedger`, while PostgreSQL paper workflow is a separate service. **Decision: KEEP SQLite for local tests only; ensure no deployed API/worker/mobile composition can instantiate it.**
- **P6-F-002 — Full end-to-end application wiring is not equivalent to PostgreSQL backend acceptance (HIGH):** backend tests do not alone prove every production entry point uses the PostgreSQL workflow and that accounting, reconciliation and recovery share one authoritative lifecycle. **Decision: require composition-root inventory, worker/API integration tests and fail-closed runtime guard.**
- **P6-F-003 — Accounting correction/reversal and lifecycle completeness remain open (MEDIUM/HIGH):** prior Priority 6 audit calls out correction/reversal and further race cases. **Decision: add explicit immutable correction/reversal records, idempotency and reconciliation tests before production accounting acceptance.**

**Priority 6 status:** PostgreSQL backend core has substantial CI evidence; full application-level execution/accounting acceptance remains OPEN. Paper-only remains mandatory.

## 3. Priority 7 — Independent Risk Gate & Human Approval

### Files inspected
- `src/nexora/portfolio/risk_gate.py`
- `src/nexora/security/approval.py`
- `src/nexora/execution/postgres_approval.py`
- `src/nexora/execution/postgres_store.py`
- `docs/PRIORITY7_EXECUTION_PATH_AUDIT_2026-12-09.md`
- `docs/PRIORITY7_CONCURRENCY_AUDIT_2026-12-09.md`

### Confirmed strengths
- Risk Gate is separate from optimizer and returns `execution_authorized=False`.
- Approval evidence binds decision digest, tenant, initiator, approver, scope, expiry and MFA timestamp.
- PostgreSQL order creation consumes approval once and checks approval binding in the same transaction.
- Prior audit records kill-switch and approval revocation/consumption race coverage.

### Findings
- **P7-F-001 — Independent reviewer sign-off remains outstanding (HIGH):** code-level separation is not independent governance. **Decision: require named independent Risk and Security sign-off with reproducible evidence before Staging acceptance.**
- **P7-F-002 — Risk policy ownership/version governance must be operationally enforced (HIGH):** source-level policy object validation does not establish approval of thresholds, effective dates, emergency changes, suitability coupling or periodic review. **Decision: require signed/versioned policy registry, maker-checker approval, expiry/revocation and audit.**
- **P7-F-003 — No live execution authorization (CRITICAL guardrail):** all reviewed execution is paper-first; no live broker route is approved. **Decision: KEEP live trading disabled; no exception in this stage.**

**Priority 7 status:** implementation evidence is substantial; independent Risk/Security acceptance and governed policy approval remain OPEN.

## 4. Priority 8 — Backup, Encryption & Disaster Recovery

### Files inspected
- `src/nexora/security/backup_encryption.py`
- `src/nexora/security/backup_archive.py`
- `src/nexora/security/restore_verification.py`
- `src/nexora/security/restore_evidence.py`
- `src/nexora/security/storage_contracts.py`
- `docs/PRIORITY8_BACKUP_RECOVERY_SECURITY_ACCEPTANCE.md`

### Confirmed strengths
- Backup encryption uses streaming AES-256-GCM and authenticates tenant/backup metadata.
- DEK generation/wrapping/unwrapping is delegated to a KMS provider contract; no local production key fallback is intended.
- Backup archive creation validates and fsyncs temporary output before no-clobber publication.
- Restore verification includes structural, tenant-data and audit-chain checks; signed restore evidence is provider-neutral.
- Prior CI records PostgreSQL 16 PITR with pg_verifybackup and WAL recovery tests; those are ephemeral CI measurements.

### Findings
- **P8-F-001 — No production KMS/HSM provider or key custody evidence (CRITICAL production blocker):** provider contract and test HMAC are not a production KMS. **Decision: DEFER; no production encrypted-backup claim until approved KMS/HSM adapter, IAM, key custody, rotation, revocation and recovery are tested.**
- **P8-F-002 — Off-site immutable backup storage is not evidenced (HIGH):** local atomic file publication is not a remote immutable backup strategy. **Decision: DEFER until remote object storage, retention lock, versioning, replication and independent access controls are validated.**
- **P8-F-003 — Production RPO/RTO and independent restore witness are not established (HIGH):** CI timings are synthetic and ephemeral, not an operational commitment. **Decision: require recurring Staging restore drills, measured RPO/RTO, signed restore evidence and independent witness.**
- **P8-F-004 — Restore promotion must remain gated on verification (HIGH):** restore module documentation says failed checks remain unverified and must not be promoted. **Decision: preserve fail-closed behavior; add operational evidence that deployment automation cannot bypass the gate.**

**Priority 8 status:** repository CI implementation has substantial evidence; production recovery acceptance remains OPEN.

## 5. Cross-priority dependency and remediation order

1. Close Priority 1 trusted approval provenance and durable egress audit; this affects external data and AI paths.
2. Close Priority 2 production membership/revocation and issuer/JWKS trust; this feeds tenant and API boundaries.
3. Close Priority 3 liquidity logic and suitability governance; this feeds portfolio/Risk policy.
4. Close Priority 4 real-data entitlements, calendar/instrument provenance and independent Quant review.
5. Preserve Priority 5 signed RLS context while proving actual deployment roles, key custody and external audit anchoring.
6. Close Priority 6 runtime composition and immutable accounting correction/reversal.
7. Close Priority 7 independent Risk review and signed policy governance.
8. Close Priority 8 KMS/HSM, immutable off-site storage and witnessed restore.

## 6. Acceptance summary

| Priority | Repository implementation evidence | External/independent blockers | Overall |
|---|---|---|---|
| 5 | Strong CI-backed RLS/tenant-context work | Production roles, key custody, off-database audit anchor | OPEN |
| 6 | PostgreSQL paper backend and reconciliation tests | End-to-end composition, correction/reversal, runtime proof | OPEN |
| 7 | Risk Gate, signed approval and race controls | Independent Risk/Security sign-off, policy governance | OPEN |
| 8 | Encryption/restore/PITR CI foundation | Real KMS/HSM, immutable remote storage, RPO/RTO witness | OPEN |

No aggregate 99% engineering score is assigned. Passing CI does not close external deployment, legal, licensing, model-risk or independent review gates. All execution remains paper-only.

---
**Last updated:** 2026-12-13.
