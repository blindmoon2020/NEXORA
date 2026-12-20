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

### 5. Crash recovery and failure injection — CLOSED for repository-level CI scope

The repository-level Stage 2 fault-injection scope is closed for the scenarios listed in section 14. Exact-head GitHub Actions evidence passed for the merged worker crash, durable transaction boundary, backup archive publication, PostgreSQL restore atomicity and PITR missing-WAL negative-control changes.

This is not a claim that every external failure mode has been exercised. Real remote upload interruption, cloud-provider receipt durability, KMS/HSM outages, physical host/power loss, production filesystem behavior and production restore topology remain external acceptance items.

### 6. Off-site encrypted immutable backup — NOT IMPLEMENTED

No object-storage account, independent cloud credentials, immutable retention lock, cross-region copy or external destination is configured. GitHub repository storage is not a backup destination for customer data. Implement only after an approved provider and retention policy are selected; do not put credentials in the repository.

### 7. Operational RPO/RTO — CI ONLY

CI reports reproducible timings for synthetic disposable databases. Production RPO/RTO requires an approved Staging topology, defined workload/data volume, monitoring, repeated drills, backup frequency, restore validation and a documented service objective. CI timing is not a production SLA.

### 8. Independent Security, Risk and Database sign-off — PENDING

Requires named reviewers independent of the implementation, documented scope, evidence reviewed, findings, severity, remediation and signed approval. A self-review or AI-generated checklist cannot substitute for these reviews.

## Release gate

Priority 8 cannot be declared complete until stages 1–8 have evidence at the required environment and trust level. The software work in PR #165 may be merged only after exact-head tests and security checks pass. External gates 4, 6, 7 (production SLA) and 8 remain open until the required people and infrastructure are actually available.


## 9. Backup encryption engineering foundation — implementation gate review (2026-12-12)

### Merged implementation evidence

- PR #168: deterministic fault injection for mid-stream encryption failure and invalid KMS data-key rejection; merged after exact-head checks.
- PR #169: atomic no-clobber publication for encrypted and decrypted artifacts, directory fsync, source-file mutation detection during streaming encryption, and SHA-256 digests for plaintext and encrypted output; merged as `ce3fcde5b7fd175df5f878d6041f06e4cab6ecbf`.
- PR #169 exact-head `4544a3b8cbaab801875170b2b2d8f5228a944ffd`: all 7 check-runs completed successfully: test, portfolio-optimizer, chromium-e2e, security, oidc-verification, postgres16 and postgres-integration.
- Artifact publication uses a same-directory hard link and fails rather than replacing an artifact that appeared concurrently. Temporary files are created with restrictive permissions and cleaned on handled failures.
- Encryption reports distinct plaintext and ciphertext SHA-256 values; storage manifest/provider contracts bind encrypted digest and byte size to provider receipts.
- Decryption validates the GCM authentication tag before publishing plaintext. KMS unwrap errors fail closed and do not publish a restore artifact.
- Unit tests cover round-trip encryption, tenant binding, tampered authentication tag, rotation/revocation behavior using FakeKMS, invalid key material, mid-stream injected failure, source mutation and destination-creation race.

### Engineering-stage disposition

**Status: CLOSED for repository-level implementation and CI-verifiable engineering scope only.**

This closure does not certify production deployment or external operational readiness. The following remain explicitly outside this stage's completed scope and must be satisfied before production use:

1. A real, approved KMS/HSM adapter, tenant IAM policies, key custody, rotation runbook, revocation/recovery policy and provider audit evidence. FakeKMS remains test-only.
2. A real remote object-storage adapter with independently controlled credentials, immutable retention/Object Lock, versioning, off-site or cross-region replication and tested retrieval.
3. Operational key zeroization guarantees beyond Python process memory handling; Python immutable byte objects cannot provide a reliable explicit zeroization guarantee.
4. Production filesystem/platform validation for hard-link and directory-fsync semantics on the selected deployment platform; CI evidence is not a cross-platform guarantee.
5. Independent restore witness, separately administered restore target, production workload restore drills and measured RPO/RTO.
6. Independent Security, Risk and Database sign-off.

No customer data, production secrets, cloud KMS or remote object-storage credentials are present in this public repository. Paper Trading remains the only permitted execution mode.


## 10. Crash/fault injection — PostgreSQL 16 worker recovery (2026-12-12)

### Executable scenarios added on the dedicated Stage 2 branch

- **SIGKILL during an open PostgreSQL consumer transaction:** a separate worker process writes a DB-local effect, signals the parent while the write is still uncommitted, and is forcibly killed. The test verifies PostgreSQL rolls back both the effect and inbox row, then a restarted worker reclaims the expired lease, applies the effect once and acknowledges it.
- **SIGKILL after consumer commit but before outbox acknowledgement:** a separate worker commits the consumer effect and inbox record, then exits abruptly without acknowledging. A restarted worker reclaims the expired lease; the inbox suppresses the handler replay and the new worker safely acknowledges the event. The persisted effect count must remain exactly one.
- Both scenarios use independent processes and PostgreSQL connections, the nexora_runtime non-superuser NOBYPASSRLS role, tenant-scoped rows and real PostgreSQL transaction/connection failure semantics. The PostgreSQL 16 GitHub Actions service is the execution environment.

### Acceptance boundary

These tests are submitted for exact-head PostgreSQL 16 CI; they are **not passed evidence until the workflow completes successfully**. They exercise worker/outbox transaction recovery, not remote object-storage upload interruption, real KMS/HSM outages, physical host power loss, production filesystem durability, or a production restore environment. Those fault boundaries remain open for subsequent Stage 2 items.


## 11. Additional PostgreSQL 16 durable-boundary fault drills

Added on the dedicated Stage 2 follow-up branch:

- **SIGKILL after acknowledgement SQL but before transaction COMMIT:** verifies PostgreSQL rolls back both the delivered state and the delivered audit row. The event remains leased, the old lease token is superseded after expiry, and a restarted worker performs the only durable acknowledgement.
- **SIGKILL after outbox INSERT but before transaction COMMIT:** verifies an uncommitted event and its audit evidence are not visible after the database backend is killed.
- Both drills use spawned worker processes, independent PostgreSQL sessions, explicit synchronization pipes and hard process termination. The assertions inspect durable rows from a fresh connection after process death.
- These tests supplement the merged PR #171 scenarios for a killed consumer transaction and a crash after consumer commit but before acknowledgement.
- Exact-head PostgreSQL 16 CI is the acceptance authority; no passing result is claimed before the required checks complete.

## 12. PostgreSQL 16 restore atomicity fault drill

- Added an integration test that creates a real PostgreSQL 16 custom-format archive containing two ordered tables, then deliberately creates a conflicting later table in the restore target.
- The pg_restore command uses exit-on-error and single-transaction behavior. It must fail at the injected conflict and roll back the earlier table creation and data. A fresh PostgreSQL connection verifies that the earlier object is absent and the pre-existing conflict table remains empty.
- The test runs against the PostgreSQL 16 service container in GitHub Actions. It verifies transactional restore failure behavior; it does not simulate physical disk loss or validate a production restore host.
- Exact-head CI is required before accepting this drill.

## 13. PostgreSQL backup archive crash safety — implementation submitted

- A provider-neutral archive publisher writes to a private same-directory temporary file, validates the completed archive, fsyncs it, and publishes it with no-replace atomic linking plus directory fsync.
- Writer or validator exceptions remove the temporary file and leave the final destination absent.
- A hard process kill during archive generation cannot publish the final destination. It can leave a private temporary file; a read-only orphan-discovery helper identifies old candidates but never deletes them automatically.
- The writer/validator callbacks are intended to wrap PostgreSQL `pg_dump` and `pg_restore --list`; the helper itself does not claim a production PostgreSQL invocation or remote storage integration.
- Exact-head unit and integration CI is required. Manual review remains mandatory before deleting any discovered orphan because an old candidate could belong to a still-running long backup.


## 14. Stage 2 — crash/fault injection closure (2026-12-12)

**Disposition: CLOSED for repository-level implementation and CI-verifiable synthetic/ephemeral infrastructure scope.**

### Merged implementation and test evidence

- **PR #171** — PostgreSQL 16 worker hard-crash recovery: SIGKILL during an uncommitted consumer transaction; SIGKILL after consumer commit but before outbox acknowledgement; lease reclaim, inbox idempotency and single durable side effect. Exact-head workflows: 6/6 successful.
- **PR #172** — PostgreSQL 16 durable boundaries: SIGKILL after acknowledgement SQL but before transaction commit, and after outbox insert but before commit; fresh-connection assertions prove rollback and no partial audit/event visibility. Exact-head workflows: 6/6 successful.
- **PR #168 and PR #169** — encryption stream failure/invalid DEK rejection; no-clobber atomic publication, directory fsync, source mutation detection, digest verification and concurrent destination race. PR #169 exact-head workflows: 6/6 successful.
- **PR #175** — crash-safe backup archive publication: private temporary file, validation before publication, fsync, no-replace atomic link, writer/validator failure cleanup, SIGKILL during generation and read-only orphan discovery. Exact-head workflows: 6/6 successful. Merged as `f2bf0599d5752c63959b729a3a6ccc1fe4ff7018`.
- **PR #177** — PostgreSQL 16 atomic restore failure: injected later-object conflict under `pg_restore --exit-on-error --single-transaction`; fresh connection confirms earlier objects/data roll back and the pre-existing conflict object remains unchanged. Exact-head workflows: 6/6 successful. Merged as `900ba1a241f61e04782ecc864af79b49a1d39efd`.
- **PR #178** — deterministic PITR missing-WAL negative control: checks final container exit and WAL/recovery diagnostics rather than treating transient read-only readiness as successful promotion. Exact-head workflows: 6/6 successful. Merged as `4393b31efd8680a4e57a8dcf385e5da3161e4cf9`.
- Existing PostgreSQL outbox tests also cover bounded retry/dead-letter transitions, lease renewal/expiry, stale-token rejection, tenant RLS, append-only audit hash-chain behavior and worker supervision recovery.

### Remaining external/non-CI gates

1. Real object-storage upload interruption, multipart abort/resume, provider idempotency and immutable Object Lock behavior. No cloud provider is connected.
2. Real KMS/HSM outage, rotation/revocation and key custody/IAM. FakeKMS is test-only.
3. Physical host power loss, storage controller/cache failure and production filesystem durability.
4. Off-site/cross-region encrypted backup, independently controlled credentials and independent restore target.
5. Independent human restore witness and signed Security, Risk and Database reviews.
6. Production workload RPO/RTO measurements and operational monitoring.

**Boundary:** Stage 2 closure means the listed software paths have repository tests and exact-head CI evidence. It does not certify production readiness, customer-data hosting, independent sign-off, regulatory compliance or live trading. Paper Trading remains the permitted execution mode.


## 15. Stage 3 — restore verification and reconciliation closure (2026-12-12)

**Disposition: CLOSED for repository engineering implementation and CI-verifiable PostgreSQL 16 integration.**

Merged PRs: #182, #184, #185, #187, #188, #191, #192, #195, #196, #197 and #199.

The merged implementation now provides:
- Tenant-aware restore verification with stable schema fingerprinting, row-level SHA-256 reconciliation, audit-chain verification and PostgreSQL sequence-state comparison.
- Runtime role least-privilege checks, forced RLS checks and cross-tenant read/write negative tests.
- Versioned signed restore evidence binding tenant/backup identity, encrypted artifact digest/size, schema/data/audit/sequence evidence and explicit write/sequence quiescence attestations.
- A machine-readable verification report and fail-closed promotion decision; report persistence is local atomic no-replace only.
- An end-to-end PostgreSQL 16 custom archive → AES-256-GCM encrypt/decrypt → separate target restore → signed evidence verification drill.
- A post-restore tamper negative control proving content-only changes block promotion.

### Stage 3 external gates still pending

1. Production KMS/HSM and managed signing/DEK services, key custody, IAM, rotation/revocation and independent audit.
2. Remote immutable object storage/Object Lock, off-site/cross-region backups and independent credentials.
3. Operationally enforced application-write and sequence-write quiescence, or validated exported-snapshot/pg_dump snapshot integration.
4. Remote immutable restore-report storage, independent restore witness and independent Security/Risk/Database sign-offs.
5. Production RPO/RTO measurements, Staging, physical power-loss/storage failure tests and operational monitoring.

**Boundary:** Stage 3 closure is not production readiness, regulatory approval, or permission for Live Trading. Paper Trading remains the default execution mode.


## 16. Stage 4 — Worker Supervision, Retry and Recovery (2026-12-12)

**Disposition: CLOSED for repository implementation and CI-verifiable behavior.**

Merged PRs: #201, #202 and #203.

Verified:
- Bounded worker supervision and exponential restart/event retry policies.
- Graceful shutdown, hard-kill lease recovery, stale-token fencing and PostgreSQL connection-loss recovery.
- Real PostgreSQL 16 service restart with committed lease reclaim and a single idempotent inbox/ACK; separate stale-token tests prove a reclaimed lease cannot repeat a DB-local probe effect.
- Tenant-isolated immutable quarantine, separate worker/operations roles, scoped one-time release and evidence-digest-bound audit hash.
- Signed backup/restore reconciliation includes the new outbox and quarantine state.
- Fail-closed worker CLI, protected DSN credential-file support, structured lifecycle logs and hardened systemd template.
- Exact PR #203 CI: six required workflows succeeded; NEXORA CI reported 924 passed and 93 skipped. Post-merge CI on main also succeeded.

### Stage 4 external gates
- Application-specific reviewed handler module is not yet implemented; the example is intentionally a placeholder.
- No Linux host/systemd deployment or persistent Staging has been provisioned.
- LOGIN database identities, role memberships, TLS/CA, metrics/alerting and independent human approval/evidence verification remain external.
- Production KMS/HSM, immutable remote backup, off-site storage, measured RPO/RTO, physical failure drills and independent Security/Risk/Database sign-offs remain outstanding.

**Boundary:** Stage 4 closure is not Production Readiness, regulatory approval, or permission for Live Trading. Paper Trading remains the default.


## 10. PostgreSQL 16 backup / restore / PITR re-verification (2026-12-20)

### Latest observed CI evidence

The PostgreSQL 16 integration workflow on merge commit `613612d259c18508af413b712d167427362002fe` completed successfully. Its structured output recorded:

- Logical custom archive: 1,894 bytes; backup duration 0.116053 s; restore duration 0.084123 s; one synthetic row restored; post-backup commit excluded; simulated RPO window 0.196635 s.
- Physical PostgreSQL 16.16 base backup: 40,401,472 bytes; `pg_verifybackup` manifest verification passed; four archived WAL segments observed.
- PITR recovery reached queryable promotion in 0.655221 s in that ephemeral run; markers A and B were present and marker C after the recovery target was excluded.
- The negative PITR control with a missing WAL archive failed closed.
- These are CI measurements from a disposable runner and synthetic data; they are not contractual RPO/RTO or production performance claims.

### Existing verified test coverage

- `tests/test_postgres_backup_restore.py`: custom archive/restore, transactional rollback on restore conflict, encrypted backup round trip into a separate database, signed source evidence, tenant table digest comparison, and promotion blocking after same-row-count data tampering.
- `tests/test_postgres_wal_pitr.py`: PostgreSQL 16 physical base backup, manifest verification, WAL archive, target-time recovery, promotion, and missing-WAL negative control.
- `tests/test_backup_encryption.py`: AES-256-GCM authentication, tenant/backup binding, no plaintext publication on authentication failure, key rotation/revocation, source mutation and atomic publication failure paths.
- `tests/test_backup_archive.py`: archive publication only after validation, cleanup on validator failure, SIGKILL during archive generation, and read-only orphan discovery.
- `tests/test_backup_provider.py`: immutable retention receipt validation, tenant/object identity, digest/size verification, actual downloaded bytes, and legal-hold policy checks.
- `tests/test_restore_evidence.py` and `tests/test_restore_report.py`: signed evidence, freshness, quiescence, tamper rejection and fail-closed promotion decisions.

### External acceptance gates remain open

- Independent restore witness in a separate administrative trust domain: **NOT ACCEPTED**.
- Real off-site encrypted immutable object storage and provider receipt durability: **NOT IMPLEMENTED**.
- Production KMS/HSM, key custody, IAM and provider audit evidence: **NOT CONFIGURED**; test KMS/signers are ephemeral test doubles.
- Persistent Staging restore target, repeated full-volume drills, host/power/storage failure and regional recovery: **NOT VERIFIED**.
- Production RPO/RTO objectives and Security/Risk/Database independent sign-offs: **PENDING**.

Priority 8 therefore remains open at the external operational gates above. The successful CI drills establish reproducible software-level recovery behavior only.
