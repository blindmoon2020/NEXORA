# Backup, Restore and Disaster-Recovery Independent Review

**Review date:** 2026-12-22  
**Repository:** `blindmoon2020/NEXORA`  
**Review base:** `main` after Worker Resilience PR #318 squash merge  
**Scope:** repository code, PostgreSQL 16 CI definitions, existing backup/PITR tests, and previously published CI evidence  
**Disposition:** software-level recovery implementation exists; external/operational disaster-recovery acceptance remains OPEN.

## 1. Verified repository state

- Worker Resilience PR [#318](https://github.com/blindmoon2020/NEXORA/pull/318) was marked ready and squash-merged after all seven exact-head workflows passed for `0e5f6f9451a8693cfb8087dbce99af8b9280d238`.
- Merge commit: `d906cab6a7b8c17d1abcb02b847df56bf9831673`.
- Six push workflows were queued for the merge commit at review time: NEXORA CI, NEXORA PostgreSQL Integration, NEXORA Security Checks, Stage 7 Worker Smoke, OIDC JWT Verification, and PostgreSQL 16 Integration. Their queued state is not a pass; post-merge evidence must be checked separately.
- Backup/PITR code and tests are present in `src/nexora/storage`, `src/nexora/security`, and `tests/test_postgres_backup_restore.py` / `tests/test_postgres_wal_pitr.py`.

## 2. Logical backup and restore — software CI evidence

The existing PostgreSQL integration job provisions a disposable PostgreSQL 16 service and runs the backup/restore test module. The test:
- creates isolated source and target databases;
- uses PostgreSQL custom-format `pg_dump` and `pg_restore`;
- restores with `--exit-on-error --single-transaction`;
- confirms the pre-backup marker is present and the post-backup committed marker is absent;
- records archive byte size, SHA-256, backup duration, restore duration and a synthetic backup-window metric;
- includes a late-conflict negative test to ensure a failed single-transaction restore does not leave a partial restore.

The test is skipped when `NEXORA_TEST_POSTGRES_DSN` is not configured; the dedicated CI workflow supplies that DSN. This is a real PostgreSQL service-container test, but it is not a production restore.

## 3. Physical base backup and WAL/PITR — software CI evidence

The dedicated PITR test is enabled in `.github/workflows/postgres-integration.yml` with `NEXORA_ENABLE_WAL_PITR_DRILL=1`. It:
- starts a separate PostgreSQL 16 container with WAL archiving enabled;
- creates marker A, takes a physical base backup with `pg_basebackup`, and verifies the backup manifest with `pg_verifybackup`;
- commits marker B, chooses a recovery target, then commits marker C;
- waits for `pg_stat_archiver` to confirm a new archived WAL segment;
- restores the base backup with a WAL restore command into a separate container;
- requires successful promotion and exactly markers A and B, excluding C;
- includes a negative control with an empty WAL archive and requires recovery to fail closed with a WAL/restore diagnostic;
- cleans up disposable containers and temporary directories in a `finally` path.

Previously recorded CI evidence in `docs/reports/backup-restore-disaster-recovery-audit-2026-12-20.md` reports PostgreSQL 16.16, a 40,401,472-byte physical base backup, successful `pg_verifybackup`, four archived WAL segments, promotion in 0.655221 seconds, markers A/B restored and C excluded. These figures belong to the earlier cited CI run and must not be attributed to the new merge commit unless its own artifact confirms them.

## 4. Encryption, integrity and key lifecycle

Repository implementation and tests cover streaming AES-256-GCM encryption, tenant/backup identity binding as authenticated data, ciphertext/plaintext digests, fail-closed authentication, atomic publication, source-mutation detection, KMS-provider contracts, rotation and revocation behavior.

**Trust boundary:** the KMS used in CI is a test double (FakeKMS). The reviewed evidence does not establish real KMS/HSM custody, provider IAM, separation of duties, hardware-backed key protection, cloud audit logs, or disaster recovery for the key-management plane. Python process-memory handling also cannot claim reliable explicit zeroization of immutable byte objects.

## 5. Off-site storage and independent witness

Not demonstrated by the repository/CI evidence reviewed:
- a real remote object-storage account or adapter configured for NEXORA backup artifacts;
- independently administered credentials and a separate administrative trust domain;
- provider-side immutable retention/Object Lock, versioning, legal hold, cross-region replication, and verified durability receipts;
- an independently controlled restore target;
- a human witness independent of the implementation team who verifies signatures, tenant scope, audit chain, schema, row digests and restore outcome.

A GitHub repository, workflow artifact, local temporary directory or disposable CI service is not a customer-data backup destination.

## 6. Correct interpretation of RPO/RTO

CI duration metrics are engineering measurements only:
- The logical test's `simulated_rpo_seconds` is derived from timestamps around the synthetic pre-backup marker. It is a synthetic backup-window proxy, not measured production data loss or an approved RPO.
- The PITR test's recovery duration measures the disposable container's recovery-to-queryable interval using a local archive. It excludes outage detection, incident declaration, infrastructure provisioning, remote artifact retrieval, KMS recovery, network constraints, validation by independent operators and service traffic restoration.
- The prior reported values are not contractual or production RPO/RTO objectives.

Production RPO/RTO must be agreed, instrumented and repeatedly measured on an approved Staging topology at representative data volumes.

## 7. Staging, Security and Risk gates

No persistent approved Staging topology, customer-data dataset, production secret, remote backup provider, production KMS/HSM or independent restore witness was available in the evidence reviewed. Therefore:
- Staging acceptance: **OPEN**.
- Independent Security sign-off: **PENDING**.
- Independent Risk sign-off: **PENDING**.
- Independent Database/Operations sign-off: **PENDING**.
- Production disaster-recovery acceptance: **NOT APPROVED**.

An AI-generated review or self-review cannot substitute for named independent human approvals. No customer data, production credentials or live trading are authorized by this review.

## 8. Next executable gates

1. Verify all six post-merge workflow runs on merge commit `d906cab6a7b8c17d1abcb02b847df56bf9831673`, including the PostgreSQL integration run that executes both logical restore and PITR.
2. Download and inspect the exact-run metrics artifact; preserve run ID, commit SHA, artifact SHA-256 and raw metrics.
3. Add a provider-backed integration test only after an approved free/available object-storage target and isolated credentials are supplied through GitHub Actions secrets or an equivalent secure mechanism. Never commit credentials.
4. Conduct a restore drill into a separately administered Staging target and obtain an independent witness record.
5. Establish approved RPO/RTO targets, run repeated representative-volume drills, and collect Security, Risk, Database and Operations sign-offs.

## 9. Acceptance decision

**Software-level logical backup/restore and WAL/PITR:** implementation and current merge-commit PostgreSQL integration evidence passed. The exact run and measured values are recorded in Section 10.

**Off-site encrypted backup, production key custody, independent restore witness, persistent Staging and production RPO/RTO:** not proven and remain open.

This review intentionally does not claim full Priority 8 completion or production disaster-recovery readiness.


## 10. Exact post-merge PostgreSQL 16 evidence (2026-12-22)

- Worker Resilience PR #318 merge commit: `d906cab6a7b8c17d1abcb02b847df56bf9831673`.
- Workflow: [NEXORA PostgreSQL Integration run 51034950435](https://github.com/blindmoon2020/NEXORA/actions/runs/51034950435).
- Job: `postgres-integration`, completed successfully.
- The job's step list confirms both the logical backup/restore step and the isolated PostgreSQL 16 WAL/PITR drill completed successfully.
- Job log reports PostgreSQL `16.16`.

### Logical backup/restore metrics from run 51034950435

| Metric | Observed |
|---|---:|
| Archive bytes | 1,894 |
| Backup duration | 0.123386 s |
| Restore duration | 0.094246 s |
| Synthetic backup-window proxy | 0.205549 s |
| Restored rows | 1 |
| Post-backup marker excluded | Yes |
| SHA-256 | `e53410b41ac9b3be4ce0034bcf998ef4d5067b436d12208224c7f2fe4a1041b5` |

### WAL/PITR metrics from run 51034950435

| Metric | Observed |
|---|---:|
| Physical base backup bytes | 40,401,472 |
| `pg_verifybackup` | Passed |
| Archived WAL segments | 4 |
| Source setup + base backup | 2.432997 s |
| Recovery start to queryable | 0.696537 s |
| Restored markers | A, B |
| Marker C excluded | Yes |
| Recovery promotion | Passed |

These are exact-run synthetic CI measurements from a disposable PostgreSQL 16.16 environment. The 0.205549-second value is not a production RPO, and the 0.696537-second recovery interval is not a production RTO. The PostgreSQL 16 Integration worker workflow on the same merge commit was still in progress at the time this evidence was captured; it is a separate workflow and does not change the successful PostgreSQL backup/PITR job result.
