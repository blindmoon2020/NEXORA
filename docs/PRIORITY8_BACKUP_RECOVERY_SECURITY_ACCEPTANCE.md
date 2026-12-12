# Priority 8 — Backup, Recovery and Security Acceptance Matrix

**Updated:** 2026-12-12  
**Policy:** free GitHub Actions CI and synthetic data only until an approved Staging environment exists.  
**Safety:** Paper Trading only. No customer data or production credentials in this public repository.

## Evidence-backed progress

### 1. WAL / Point-in-Time Recovery (PITR) — CI implementation merged

- PR: #164
- Tested head: `7c3826e558556990a1ad8573b33748fa8cffcf72`
- Merge commit: `5ebba1ab9f5810a3b39f4dd766664db6c9dc4008`
- Exact-head required workflows: 6/6 successful.
- PostgreSQL version: 16.16.
- Base backup: 40,401,472 bytes; `pg_verifybackup` manifest verification passed.
- Archived WAL segments reported: 5.
- Recovery-to-query duration: 0.634684 seconds in the ephemeral CI run.
- Restored markers: A and B; post-target marker C excluded.
- Promotion: passed.
- Negative control with an empty WAL archive: passed; the target did not become ready and the failure diagnostics identified WAL/restore recovery.
- Metrics are synthetic CI measurements, not a production RPO/RTO commitment.

### 2. Encryption at rest — implementation proposed in PR #165

- Streaming AES-256-GCM file encryption.
- Tenant ID and backup ID are authenticated as additional data.
- Ciphertext is written to a private temporary file; decryption output is published only after GCM authentication succeeds.
- DEK generation and wrapping are delegated to the KMS provider contract.
- No local production key store or fallback is implemented.
- Status: PR #165 merged at `408c35e8efee0631ca2d00b233a132e76a9a5bc8`; all 7 exact-head workflows and 5 post-merge workflows passed. No production KMS provider is configured.

### 3. Key management, rotation and revocation — contract and tests proposed in PR #165

- KMS provider contract supplies data-key generation, unwrap, rotation and revocation.
- Test-only FakeKMS exercises key rotation and fail-closed revocation.
- Old backup decrypts while its key remains active; revocation blocks future decrypt.
- Status: contract and test implementation merged in PR #165; exact-head and post-merge CI passed. No real KMS/HSM provider, IAM policy, key custody or cloud audit evidence exists.

## Remaining acceptance gates

### 4. Independent restore witness — NOT ACCEPTED

The CI PITR drill restores into a separate disposable PostgreSQL container. This is not an independent human witness or a separate administrative trust domain. Acceptance requires a reviewer who did not implement the backup, a separately controlled restore target, signed evidence, integrity checks and tenant-scope verification.

### 5. Crash recovery and failure injection — PARTIAL

Existing worker lease/reclaim and process-restart integration coverage is separate from the PITR drill. Remaining work includes crash injection at every durable backup, archive, encryption, key-rotation, restore and promotion boundary, plus idempotent retry and cleanup verification.

### 6. Off-site encrypted immutable backup — NOT IMPLEMENTED

No object-storage account, independent cloud credentials, immutable retention lock, cross-region copy or external destination is configured. GitHub repository storage is not a backup destination for customer data. Implement only after an approved provider and retention policy are selected; do not put credentials in the repository.

### 7. Operational RPO/RTO — CI ONLY

CI reports reproducible timings for synthetic disposable databases. Production RPO/RTO requires an approved Staging topology, defined workload/data volume, monitoring, repeated drills, backup frequency, restore validation and a documented service objective. CI timing is not a production SLA.

### 8. Independent Security, Risk and Database sign-off — PENDING

Requires named reviewers independent of the implementation, documented scope, evidence reviewed, findings, severity, remediation and signed approval. A self-review or AI-generated checklist cannot substitute for these reviews.

## Release gate

Priority 8 cannot be declared complete until stages 1–8 have evidence at the required environment and trust level. The software work in PR #165 may be merged only after exact-head tests and security checks pass. External gates 4, 6, 7 (production SLA) and 8 remain open until the required people and infrastructure are actually available.
