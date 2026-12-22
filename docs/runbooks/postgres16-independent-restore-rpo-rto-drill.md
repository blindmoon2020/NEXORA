# PostgreSQL 16 Independent Restore Drill — Runbook and RPO/RTO Evidence Contract

**Date:** 2026-12-22  
**Status:** design and evidence contract; production Staging drill NOT YET EXECUTED  
**Database:** PostgreSQL 16  
**Execution mode:** synthetic data only until approved Staging and data authorization exist.

## 1. Purpose and acceptance boundary

This runbook defines how NEXORA will prove that an encrypted PostgreSQL 16 backup can be restored by an operator who is independent of the source environment and who does not reuse the source host's administrative credentials.

A passing local CI test is necessary but insufficient. The final acceptance requires a separately administered restore target, independently controlled restore identity, recoverable key material, remote backup copy, an independent witness and repeated measured drills.

No production RPO/RTO target is invented in this document. Business/Risk/Operations owners must approve target values before a drill can be judged against an SLA.

## 2. Trust domains

| Domain | Required control | Must not share |
|---|---|---|
| Source PostgreSQL 16 | Least-privilege backup role; TLS; source audit; backup manifest | Restore administrator credentials |
| Backup storage | Separate storage account/namespace; immutable retention; version/identity evidence; encryption at rest | Source DB admin and restore admin |
| Key management | Production KMS/HSM or approved key service; key IDs; rotation/revocation audit | Backup object-store writer identity |
| Restore environment | Separate host/project/network; clean PostgreSQL 16; restore-only identity | Source host, source superuser, source worker identity |
| Witness/evidence | Independent reviewer; signed evidence manifest; UTC timestamps; artifact digests | Implementation operator who ran the drill |
| Application validation | Read-only smoke identity; tenant and ledger integrity checks | Production write credentials |

A local CI runner can exercise the software sequence but cannot establish these independent trust domains.

## 3. Drill modes

### A. Logical backup and restore

1. Record source server version, schema/migration head, database size and source timeline.
2. Create a PostgreSQL 16 custom-format pg_dump using a least-privilege backup identity.
3. Encrypt the archive using the approved NEXORA envelope format.
4. Record plaintext/ciphertext byte counts and SHA-256 digests; sign the backup manifest.
5. Transfer the encrypted artifact to the approved remote immutable store.
6. Provision a clean, separate PostgreSQL 16 target with no source credentials.
7. Retrieve the exact artifact using a restore-only storage identity; verify object identity, retention policy, byte count and ciphertext digest.
8. Obtain/unwrap the data key through the restore-specific KMS grant; decrypt to a protected temporary location.
9. Verify plaintext digest, archive listing and PostgreSQL tool major version.
10. Restore with --exit-on-error and --single-transaction; run schema, row-count, tenant, ledger, sequence, audit-chain and reconciliation checks.
11. Run application read-only readiness probes; do not enable customer writes.
12. Independent witness reviews and signs the evidence package.

### B. Physical base backup and WAL/PITR

1. Configure PostgreSQL 16 WAL archiving and record system identifier, timeline, checkpoint LSN and WAL segment settings.
2. Take pg_basebackup with a verified manifest; run pg_verifybackup.
3. Archive WAL continuously to a separate durable target and record each object digest.
4. Maintain an independent commit-acknowledgement witness stream. The witness records the sequence and UTC time after the source confirms each commit.
5. Declare the simulated/real incident at a recorded UTC timestamp.
6. Restore the base backup into a clean, separate PostgreSQL 16 target; fetch the required WAL objects and verify each digest.
7. Recover to the agreed target (latest consistent point or approved PITR target), promote and record recovery timeline/LSN.
8. Compare recovered commit sequence with the independent witness stream; identify the latest acknowledged commit present in the restored target.
9. Run database integrity and application read-only readiness checks.
10. Independent witness signs the result and confirms that no source credentials or source host were reused.

### C. Failure-injection matrix

| Failure | Expected safe result |
|---|---|
| Missing/corrupt base backup | Restore blocked before promotion |
| Missing/corrupt WAL segment | PITR fails closed; no false successful promotion |
| Wrong tenant/key identity | Decryption/verification rejected |
| Revoked or unavailable KMS key | Restore blocked with explicit key failure; no plaintext published |
| Wrong schema/audit/ledger digest | Promotion blocked |
| Cross-tenant artifact reference | Rejected before decrypt/restore |
| Restore target already contains conflicting objects | Transactional restore rolls back; no partial promotion |
| Network interruption during fetch | Resume/retry from verified immutable object identity; digest rechecked |
| Source and restore credentials accidentally shared | Security acceptance fails |
| Bucket-lock policy absent or weakened | Backup write/promotion gate fails closed |

## 4. RPO measurement contract

RPO is not backup duration. For each drill, the witness must have an independently persisted record of acknowledged source commits.

Definitions:
- incident_time_utc: the UTC time at which the source becomes unavailable or the incident is declared, according to the drill's agreed scenario.
- latest_recovered_ack_utc: the acknowledgement time of the newest source commit that is present in the restored target.
- observed_rpo_seconds = incident_time_utc - latest_recovered_ack_utc.

The drill must also record:
- latest_acknowledged_source_sequence;
- latest_recovered_sequence;
- lost_acknowledged_sequence_range;
- recovered timeline and LSN;
- clock synchronization status and maximum clock offset.

If all acknowledged commits are present, report observed RPO as zero only when the witness sequence and clock resolution support that conclusion. Never infer zero from an empty difference or a test that did not generate commits.

## 5. RTO measurement contract

RTO includes the full agreed recovery service path, not only the PostgreSQL process startup.

Record these UTC and monotonic timestamps:
1. incident_declared_at;
2. restore_authorized_at;
3. restore_target_ready_at;
4. remote_artifact_fetch_started_at / completed_at;
5. key_recovery_started_at / completed_at;
6. decrypt_started_at / completed_at;
7. database_restore_started_at / completed_at;
8. WAL_replay_started_at / completed_at;
9. database_integrity_passed_at;
10. application_readiness_passed_at;
11. independent_witness_accepted_at.

For service restoration, observed RTO is application_readiness_passed_at minus incident_declared_at. Also publish database-only recovery duration as a subordinate metric. Keep all timestamps in UTC and use monotonic clocks for durations within a single process.

A synthetic CI metric named recovery_start_to_query_seconds is only a database/container sub-interval; it is not end-to-end RTO.

## 6. Required evidence artifact

Each drill must produce a machine-readable JSON manifest and human-readable report containing at least:

- drill_id, repository, commit_sha, workflow_run_id, environment_id;
- PostgreSQL server/client versions, OS/container image digest and schema migration head;
- source and restore identities (non-secret identifiers only);
- backup artifact URI/reference, object identity, ciphertext/plaintext bytes and SHA-256;
- key_id and KMS operation audit references (never key material);
- base backup manifest result, WAL segment count and per-segment digest summary;
- incident_time_utc, latest_recovered_ack_utc, observed_rpo_seconds;
- all restore phase timestamps and observed_rto_seconds;
- source/recovered commit sequence and LSN/timeline;
- row counts, table digests, tenant checks, ledger balance, audit-chain head and reconciliation result;
- independent witness identity, review outcome, signature and evidence digest;
- limitations, skipped controls and explicit PASS/FAIL/BLOCKED decision.

Artifacts must not contain passwords, tokens, private keys, plaintext customer records or unredacted connection strings.

## 7. Current CI baseline — not production objectives

Previously captured PostgreSQL 16.16 disposable-CI evidence includes:
- Logical custom archive: 1,894 bytes; backup 0.123386 seconds; restore 0.094246 seconds; synthetic backup-window proxy 0.205549 seconds.
- Physical base backup: 40,401,472 bytes; pg_verifybackup passed; four archived WAL segments; recovery start-to-queryable 0.696537 seconds.

These are small synthetic test datasets on ephemeral CI infrastructure. The logical backup-window proxy is not RPO. The physical recovery interval excludes remote retrieval, production KMS, provisioning, independent validation and service cutover. Neither value is an approved production RPO/RTO.

The #323 post-merge PostgreSQL 16 workflow separately ran a 10-minute worker-pool soak. It did not publish multi-hour soak metrics or restore RPO/RTO.

## 8. Acceptance criteria

A drill can be marked PASS only when all are true:
- Restore target is independently administered and not the source host/database.
- Restore uses separate least-privilege credentials and approved key-recovery process.
- Artifact and WAL integrity are verified before use.
- Tenant, schema, ledger, audit, sequence and reconciliation checks pass.
- No customer writes or live execution occur during the drill.
- RPO/RTO timestamps are complete, clock quality is recorded and measured values are compared to approved objectives.
- Independent witness verifies evidence digest and signs the report.
- Security, Risk, Database and Operations owners approve the residual risk.

Otherwise the drill is FAIL or BLOCKED; it cannot be marked PASS based solely on a successful pg_restore command.

## 9. Current blockers and next executable sequence

1. Keep Stage 6 and Priority 8 OPEN.
2. Improve CI to publish structured recovery metrics as a downloadable workflow artifact on every PostgreSQL 16 integration run.
3. Add a dedicated synthetic commit-ack witness stream and explicit PITR data-loss-window measurement to the disposable CI drill.
4. Run repeated local/CI restore drills at progressively larger synthetic sizes within available free compute limits.
5. Obtain an owner-approved no-cost remote storage target and independent KMS/restore identity; do not activate paid services.
6. Deploy a separate persistent Staging target only after Security/Risk/Database approval.
7. Execute witnessed remote restore and record end-to-end RPO/RTO.
8. Close Priority 8 only after independent evidence and all sign-offs.

## 10. Decision

This runbook is a design and measurement contract. It does not claim that a separate Staging target, independent witness, remote immutable storage or production RPO/RTO drill currently exists. Current CI and local SeaweedFS results remain engineering evidence only.
