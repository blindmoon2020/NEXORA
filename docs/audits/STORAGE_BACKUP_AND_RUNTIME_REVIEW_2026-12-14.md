# Storage, Backup, Restore and Runtime Review — 2026-12-14

**Scope:** 12 storage/security/runtime implementation modules and 12 package initializers, plus 10 focused backup/restore/migration/runtime tests.
**Review type:** focused static file-by-file review with PostgreSQL 16 integration and exact-head CI evidence for recent remediations.
**Decision:** cryptographic and persistence primitives are substantially hardened, but production KMS/HSM and offsite immutable storage providers are not implemented or independently witnessed.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| src/nexora/runtime/worker_cli.py | PASS after PR #253 | Worker DSN requires sslmode=verify-full and explicit sslrootcert; no weaker libpq default accepted. Worker identity and tenant context are scoped. A real production DSN/CA and worker deployment are not evidenced. |
| src/nexora/security/restore_report.py | PASS after PR #256 | Restore promotion artifact is signed by an injected managed signer; signer key IDs and algorithms are allowlisted; artifact use re-verifies signature and recomputes allow/block semantics. Production KMS/HSM signer and trusted-key configuration remain external gates. |
| src/nexora/security/signing.py | PASS as interface; production provider absent | SigningKeyMetadata and KeyLifecycleService enforce tenant/purpose/status/version transitions. ManagedSigner is a protocol; no concrete KMS/HSM implementation or key custody evidence is present. |
| src/nexora/security/restore_evidence.py | PASS — signed source evidence contract | Canonical evidence digest binds tenant, backup, encrypted digest/size, schema, watermark, creation time and signer metadata. Verification rejects tenant/backup mismatch, stale/future evidence and invalid signatures. Signature provider is injected. |
| src/nexora/security/restore_verification.py | PASS — structural/tenant/audit verification | Rechecks restored schema, tenant scope, roles, migration state, audit chain and row-level invariants; failures are preserved as issues and prevent promotion. PostgreSQL CI is not a production restore witness. |
| src/nexora/security/backup_encryption.py | PASS after PR #258 | Streaming AES-256-GCM, tenant/backup AAD, wrapped DEK contract, private temp file and no-replace atomic publication. Decryption now requires manifest plaintext SHA-256 and byte count and verifies both before publishing. KMS provider remains an interface. |
| src/nexora/security/backup_archive.py | PASS — local archive durability | Streaming archive, fsync and atomic no-clobber publication; local filesystem behavior does not prove offsite immutability or disaster-domain separation. |
| src/nexora/security/storage_contracts.py | PASS — typed contracts | Validates key, backup and receipt metadata; contracts do not prove that a provider actually enforces its advertised guarantees. |
| src/nexora/storage/backup_provider.py | PASS after PR #257/#258 | Requires AES-256-GCM manifest, plaintext/encrypted digests and sizes; upload receipt must meet requested retention and required legal hold; download digest/size checked. This is a Protocol/validator, not a deployed object-storage provider. |
| src/nexora/storage/backup.py | LEGACY / NOT FOR PRODUCTION | SQLite backup/verification helper for local development; not encrypted, tenant-RLS protected or offsite. |
| src/nexora/storage/migrations.py | PASS — serialized migration runner | Requires a managed PostgreSQL connection, contiguous migration history and advisory-lock serialization; failed migration does not advance its ledger. Deployed migration credentials and TLS remain external. |
| src/nexora/storage/postgres.py | PASS — authenticated tenant DB boundary | Requires verified TLS for DSN construction, authenticated request-scoped tenant context, restricted role and transaction-bound context. CI role tests do not prove deployed grants or pooler configuration. |
| src/nexora/__init__.py | PASS — package metadata | Declares package version only. |
| src/nexora/ai/__init__.py | PASS — explicit public exports | Re-exports typed contracts, evaluation and advisory orchestrator; no permissive provider default. |
| src/nexora/api/__init__.py | PASS — narrow API export | Exposes NexoraAPI only. |
| src/nexora/data/__init__.py | PASS with legacy exposure note | Exports PostgreSQL entitlement store and provider interfaces, but also exports raw DataGateway and SQLiteCandleStore. Production composition must not use the low-level/SQLite paths. |
| src/nexora/execution/__init__.py | PASS with legacy exposure note | Exports PostgreSQL paper order store and legacy SQLite ledgers. Production workflow constructor must continue rejecting SQLite stores. |
| src/nexora/governance/__init__.py | PASS with legacy exposure note | Exports SQLiteDecisionLedger only; local audit ledger is not production governance. |
| src/nexora/intelligence/__init__.py | PASS — advisory evidence exports | Exposes evidence aggregation only; source authenticity remains external. |
| src/nexora/operations/__init__.py | PASS — package marker | No executable logic or public exports. |
| src/nexora/portfolio/__init__.py | PASS — constrained portfolio exports | Exposes risk, optimizer and PostgreSQL portfolio read contracts. |
| src/nexora/risk/__init__.py | PASS with legacy exposure note | Exports PostgreSQL risk store and SQLite local store; production must use authenticated PostgreSQL and verified provenance. |
| src/nexora/runtime/__init__.py | PASS — package marker | No executable logic or public exports. |
| src/nexora/storage/__init__.py | PASS with legacy exposure note | Exports PostgreSQL tenant DB plus SQLite backup helpers; local backup functions must remain excluded from production recovery. |
| tests/test_backup_archive.py | PASS — archive durability | Exercises bounded streaming, atomic publication and tamper/collision cases on local filesystem. |
| tests/test_backup_encryption.py | PASS — cryptographic negative cases | Covers tenant/backup AAD, tag tampering, key rotation/revocation, plaintext manifest mismatch and no publication on failure using test KMS. |
| tests/test_backup_provider.py | PASS — provider receipt gates | Covers digest/size mismatch, immutable flag, requested retention, legal hold and unsupported encryption algorithm. |
| tests/test_postgres_backup_restore.py | PASS — PostgreSQL 16 restore path | Exercises backup, restore verification, signed promotion report and blocked promotion cases with test-only KMS/signature provider. Not an independent offsite restore witness. |
| tests/test_postgres_migration_lifecycle.py | PASS — migration lifecycle | Covers migration order, advisory-lock serialization, rollback and schema history consistency. |
| tests/test_postgres_storage.py | PASS — tenant DB role boundary | Covers authenticated tenant context, role privilege restrictions, TLS configuration and RLS. CI roles are not deployed Staging roles. |
| tests/test_restore_evidence.py | PASS — signed evidence validation | Covers invalid signature, tenant/backup mismatch, stale/future evidence and digest changes with test provider. |
| tests/test_restore_report.py | PASS after PR #256 | Covers signed report artifact, trusted signer/algorithm allowlists, report semantic recomputation, tamper/re-hash and atomic no-replace writing. |
| tests/test_security_storage_contracts.py | PASS — storage contract boundaries | Covers key metadata, backup manifests, object receipts, tenant scope, immutable retention and invalid metadata. |
| tests/test_worker_cli.py | PASS after PR #253 | Covers secure DSN requirements, environment/file configuration, tenant identity and worker construction; actual Staging worker is not deployed. |

## Findings

1. **BACKUP-KMS-001 — Critical production gate:** ManagedSigner and KeyManagementProvider are interfaces/test doubles only. No production KMS/HSM provider, custody boundary, key policy, rotation witness, revocation witness or destruction evidence is present.
2. **BACKUP-OFFSITE-002 — High production gate:** no concrete offsite object-storage provider or independently verified immutable/WORM bucket is deployed. Receipt validators cannot prove provider behavior without a trusted implementation and external witness.
3. **BACKUP-RESTORE-003 — Critical gate fixed in PR #256:** the former restore promotion artifact trusted self-reported hashes/decision fields. PR #256 adds managed report signatures, trusted key/algorithm allowlists, and semantic recomputation. CI passed on the exact head; production KMS/HSM remains required.
4. **BACKUP-RETENTION-004 — High gate fixed in PR #257:** provider receipt must now meet the exact requested retention deadline and legal hold requirement. No provider is deployed.
5. **BACKUP-PLAINTEXT-005 — High gate fixed in PR #258:** manifest plaintext size and SHA-256 are checked after GCM authentication and before restored-file publication. CI passed on the exact head.
6. **WORKER-TLS-006 — High gate fixed in PR #253:** worker DB connection now requires verify-full and explicit CA. Production DSN, CA custody and deployed worker configuration remain unverified.
7. **LEGACY-EXPORT-007 — Medium deployment guard:** package initializers still publicly export SQLite local stores and raw DataGateway. Preserve explicit production composition guards and add packaging/deployment checks so these are never selected in production.

## Acceptance

- Encryption, restore, artifact signing and retention checks are fail-closed in code and have deterministic regression coverage.
- No production KMS/HSM, object storage, offsite immutability or independent restore witness is established.
- SQLite backup and local ledgers remain local/test only.
- Priority 8 is NOT ACCEPTED for production until KMS/HSM, offsite immutable storage, measured RPO/RTO and independent restore witness are complete.
- This review covers the listed 34 files only and does not complete the 344-file Stage 6 inventory.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
