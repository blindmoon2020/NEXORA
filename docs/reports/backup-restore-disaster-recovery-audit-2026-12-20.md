# Backup, Restore and Disaster-Recovery Evidence Audit

**Date:** 2026-12-20  
**Repository:** `blindmoon2020/NEXORA`  
**Latest verified main commit:** `6b81977cf90ee6758ecfc44c46833db1b1ee4fb4`  
**CI workflow:** NEXORA PostgreSQL Integration (PostgreSQL 16.16 disposable service / containers)

## 1. Measured logical backup and restore

Observed structured CI metrics:

| Metric | Observed value |
|---|---:|
| PostgreSQL version | 16.16 |
| Archive format | `pg_dump` custom |
| Archive size | 1,894 bytes |
| Backup duration | 0.116053 s |
| Restore duration | 0.084123 s |
| Synthetic rows restored | 1 |
| Post-backup committed row excluded | Yes |
| Simulated RPO window | 0.196635 s |
| Restore validation | Passed |

The archive is restored into a separate database. A committed marker created after the backup is absent from the restored target. The test also verifies restore conflict atomicity: a late restore conflict does not leave earlier objects partially restored when `--single-transaction` is used.

## 2. Encryption, integrity and promotion gate

The PostgreSQL integration test performs a real custom archive, encrypts it through the repository envelope-encryption implementation, decrypts it, restores into a separate database, and validates signed source evidence.

The evidence includes tenant identity, backup identity, encrypted artifact digest and byte count, schema fingerprint, table row counts and table digests, audit head and sequence state. The restored table digest is compared against the signed source snapshot.

A negative control modifies a restored JSON payload without changing the row count. The verifier detects the digest mismatch, emits a blocked restore artifact, and refuses promotion.

The KMS and signature provider in this CI test are explicitly ephemeral test doubles. They validate the contracts and cryptographic flow, not real KMS/HSM custody or an independent signing trust domain.

## 3. Physical backup and WAL/PITR

Observed structured CI metrics from the same merge commit:

| Metric | Observed value |
|---|---:|
| PostgreSQL version | 16.16 |
| Physical base backup | 40,401,472 bytes |
| `pg_verifybackup` manifest | Passed |
| Archived WAL segments | 4 |
| Source setup + base backup | 4.429026 s |
| Recovery start to queryable promotion | 0.655221 s |
| Restored markers | A, B |
| Post-target marker C excluded | Yes |
| Promotion | Passed |

The test creates marker A before the base backup, marker B after it, and marker C after the selected recovery target. Recovery promotes at the selected point and returns A and B while excluding C.

The negative control mounts an empty WAL archive for the same recovery target. The target does not become queryable/promoted and the test requires a WAL/restore diagnostic. This demonstrates fail-closed behavior when required WAL is unavailable.

## 4. Repository-level fault and storage coverage

Current tests include:

- Backup archive is published only after writer and validator success.
- Validator failure cleans temporary artifacts and never publishes the final archive.
- SIGKILL during archive generation leaves no published final archive; orphan discovery is read-only.
- AES-256-GCM authentication failure never publishes plaintext.
- Tenant and backup identity are bound to encrypted backup metadata.
- Key rotation preserves decryptability of older backups until revocation; revocation blocks decryption.
- Source mutation during encryption and partial encryption failures fail closed.
- Atomic publication does not overwrite a destination created after preflight.
- Provider receipts are checked for tenant/object identity, digest, size, immutable retention, legal hold and actual downloaded bytes.
- Restore verification rejects mismatched schema, counts, audit chain, sequence state, tenant row digest and invalid signed evidence.
- Restore promotion is blocked when evidence is stale, tampered, unsigned or fails any verification gate.

## 5. Acceptance decision

**Software-level CI recovery tests: PASS for the tested scenarios.**

**Priority 8 / Production disaster-recovery acceptance: NOT COMPLETE.**

The following are still external operational gates:

1. Independent restore witness, separate from the implementation team and in a separate administrative trust domain.
2. Real off-site encrypted immutable object storage, retention lock, versioning and provider-side durability receipts.
3. Production KMS/HSM integration, key custody, rotation/revocation controls, IAM policy and audit evidence.
4. Persistent Staging target with repeated restore drills at representative data volumes.
5. Host power loss, storage corruption, kernel failure, regional outage and remote upload interruption tests.
6. Measured and approved production RPO/RTO objectives with monitoring and independent Security/Risk/Database sign-off.

No paid services, production/customer data, production secrets, broker credentials or live trading were used. All CI measurements above are synthetic disposable-environment evidence, not a production SLA.


## 6. Post-PR #312 verification

The current main head is 6b81977cf90ee6758ecfc44c46833db1b1ee4fb4. The post-merge push workflows for PostgreSQL 16 Integration and NEXORA PostgreSQL Integration completed successfully. The PR #312 exact-head run also passed both PostgreSQL workflows and the full set of seven PR workflows.

This confirms the repository's existing software-level logical backup/restore and isolated WAL/PITR CI drills still pass after migration 0032 and the five-minute worker-pool soak changes. It does not change the external operational gates in Section 5: independent restore witness, real off-site immutable storage, production KMS/HSM, persistent Staging, representative data volumes, and approved RPO/RTO remain outstanding.
