# Stage 3 — Restore Verification and Reconciliation

## Objective

A database process starting successfully is not proof of a valid restore. Before a restored dataset can be promoted or made available, NEXORA must reconcile authenticated backup evidence against the restored database.

## Verification layers

1. Artifact identity and integrity: tenant ID, backup ID, encryption metadata, SHA-256 and byte size must match the authenticated manifest and provider receipt. Existing download-receipt and AES-GCM validation remain prerequisites.
2. Schema compatibility: compute a deterministic schema fingerprint from ordered PostgreSQL column metadata and compare it with the authenticated pre-backup snapshot.
3. Tenant-scoped row reconciliation: compare expected row counts against the restored target for an explicit allowlist of tenant-owned tables. Every table must have a tenant_id column; identifiers are strictly validated and tenant values are bound parameters.
4. Audit integrity: recompute every tenant-scoped outbox audit entry hash, verify previous-hash linkage, and compare the final chain head with authenticated backup evidence when available.
5. Fail-closed decision: any missing table, row-count mismatch, schema mismatch, broken audit chain or wrong audit head makes the report unverified. Promotion must be blocked.

## First implementation

- src/nexora/security/restore_verification.py provides schema fingerprinting, tenant row-count reconciliation and outbox audit-chain verification.
- RestoreVerificationReport is an evidence object containing counts, schema digest, audit head and explicit issues.
- The verifier uses a transaction-local tenant context and relies on PostgreSQL RLS. It does not disable RLS, mutate restored business rows or automatically promote a database.
- The initial PostgreSQL integration tests exercise matching counts, count mismatch, schema mismatch and audit-chain corruption.

## Acceptance criteria

- Correct restore with authenticated expectations produces verified=true.
- Any mismatch produces verified=false with a specific issue.
- Unsafe table/schema identifiers and invalid counts/digests are rejected before SQL execution.
- Cross-tenant reads remain constrained by the runtime role and RLS.
- No production readiness claim is made from synthetic CI fixtures; independent restore witness and production-scale restore drills remain external gates.

## Known scope limits

The expanded schema fingerprint now includes namespace ownership/ACL, relation ownership/ACL and RLS flags, columns/defaults/identity attributes, constraints, indexes, row-security policies, triggers, function/procedure definitions and security attributes, sequence definitions, extension versions, and default privileges. Sequence current values, cluster-level roles, external extension binaries, server configuration, physical tablespace layout and independently signed snapshot provenance remain separate checks. Authenticated snapshot creation/signing and independent restore witness are also separate acceptance items.


## Item 3 — tenant row-level content reconciliation

- Adds deterministic, streaming SHA-256 row digests for tenant-owned tables, ordered by the table's declared primary key.
- Digest input is length-prefixed canonical PostgreSQL row JSON plus tenant/schema/table/primary-key identity metadata. This prevents ambiguous concatenation and detects content changes even when row counts remain unchanged.
- The verifier accepts authenticated per-table row-count and digest expectations and fails closed on either mismatch.
- Tables without a primary key are rejected for row-level hashing rather than assigned an unstable order.
- The implementation uses server-side cursors and bounded fetch batches; no full-table materialization in application memory.
- Snapshot expectations must be captured and authenticated before backup. Recomputing expected values from the restored target would not provide independent verification.


## Item 4 — sequence state reconciliation

- Captures every sequence's configuration plus live last_value/is_called state.
- Compares restored sequence inventory and values against authenticated pre-backup evidence; missing, unexpected or mismatched sequences fail closed.
- The verifier does not call nextval or setval. It is read-only and does not advance restored sequences.
- Snapshot capture must be coordinated with backup consistency/write quiescence because sequence increments are not MVCC snapshots.
- Sequence current values are data state and are checked separately from the schema fingerprint, which only covers sequence definitions.


## Item 5 — runtime role and tenant isolation verification

- Adds static checks for the runtime role's least-privilege flags: NOLOGIN, NOSUPERUSER, NOBYPASSRLS, NOINHERIT, NOCREATEROLE, NOCREATEDB and NOREPLICATION.
- Rejects unexpected role memberships.
- Requires every declared tenant table to exist, have RLS enabled and forced, have at least one policy, and grant the runtime role SELECT.
- Adds behavioral PostgreSQL tests proving a tenant-scoped runtime session cannot read or insert another tenant's rows and cannot update another tenant's rows.
- Restore verification can require the role and tenant-table checks; any failure blocks verified=true.


## Item 6 — authenticated restore snapshot evidence

- Adds a versioned immutable evidence object binding tenant ID, backup ID, capture timestamp, encrypted artifact SHA-256/size, schema fingerprint, table row counts and content digests, audit-chain head, and sequence states.
- Canonical JSON serialization is deterministic; a provider-neutral signing protocol accepts a KMS/HSM-backed signer and verifier. No private key or secret is stored in the repository or evidence object.
- Restore orchestration verifies signature, tenant/backup identity, encrypted artifact digest/size and optional evidence freshness before querying the restored database.
- Only verified signed expectations are passed to schema, row digest, audit, sequence and runtime-RLS reconciliation.
- CI uses an ephemeral HMAC test provider only. Production signing requires a separately provisioned asymmetric KMS/HSM adapter, key custody, rotation/revocation policy and independent key audit.


## Item 7 — persisted verification report and fail-closed promotion decision

- Produces deterministic machine-readable JSON containing signed evidence identity, schema/data/audit/sequence/RLS results, explicit issues and an allow/block decision.
- Computes a report digest and a complete artifact digest for audit references.
- The promotion helper blocks unless signed evidence is valid, the restored database report is verified, no unresolved issue exists, and the overall state is consistent.
- Local report persistence uses mode 0600, same-directory temporary publication, fsync and no-replace atomic linking. It refuses to overwrite an existing report.
- This is a decision-support gate only; it does not execute production database promotion or connect to a remote immutable evidence store. The external storage adapter and independent approval workflow remain separate gates.


## Item 8 — end-to-end PostgreSQL 16 restore reconciliation

- Adds a separate source and target PostgreSQL 16 database test.
- Creates tenant-scoped tables with forced RLS, policies, grants and a sequence; captures source schema/data/audit/sequence evidence under a repeatable-read read-only transaction.
- Creates a real custom pg_dump archive, encrypts it with the existing AES-256-GCM envelope layer, decrypts it, and restores into a separate target database.
- Verifies the target against the signed source evidence, including encrypted artifact identity, schema fingerprint, row-level hashes, audit chain, sequence state, runtime-role privileges and RLS.
- Uses ephemeral KMS/signature test providers only. This proves the CI integration path, not production KMS/HSM, off-site storage, or a production RPO/RTO.


## Item 9 — post-restore tamper negative control

- Extends the real PostgreSQL 16 encrypted restore drill with a negative control after a successful verification.
- Changes a restored tenant row without changing its row count; the signed source digest must detect the content-only mismatch.
- Confirms the resulting machine-readable report records the mismatch and the promotion gate raises RestorePromotionBlocked.
- Persists both the successful and blocked reports atomically for audit evidence.


## Item 10 — validated source snapshot capture API

- Adds a source-side capture orchestrator that requires an active REPEATABLE READ, READ ONLY transaction, the expected runtime role, and matching tenant session context.
- Captures table digests, schema fingerprint, audit-chain head and sequence state from that validated transaction.
- Requires explicit application-write quiescence through pg_dump and sequence-write quiescence because sequence increments are not MVCC-consistent. These are operational attestations, not conditions the database can independently prove.
- Separates snapshot capture from signing: the database snapshot is captured before/during the backup window, then the encrypted artifact digest and byte count are bound and signed after encryption completes. The caller must keep writes quiesced until the archive is complete; production orchestration should use an exported PostgreSQL snapshot when concurrent writes cannot be paused.
- Adds negative tests for missing sequence-quiescence attestation and incorrect transaction isolation.


## Item 11 — signed backup-window consistency attestations

- Signed restore evidence now includes explicit application-write and sequence-write quiescence attestations.
- Evidence creation rejects missing or false attestations; the signature binds both flags to the tenant, backup artifact and restore expectations.
- The capture API requires both conditions before collecting source evidence. These remain operator/orchestrator attestations, not cryptographic proof that external writers were stopped.


---

## Stage 3 — Restore Verification and Reconciliation: engineering closure (2026-12-12)

**Status: COMPLETE — repository engineering scope.**

**Disposition:** CLOSED for implementation and CI-verifiable PostgreSQL 16 integration scope. This is not a production-readiness or live-promotion approval.

### Merged implementation

| Item | Result | Merged PR |
|---|---|---:|
| 1 | Schema, tenant row-count and audit-chain restore checks | #182 |
| 2 | Stable schema fingerprint across runtime/admin roles | #184 |
| 3 | Streaming tenant row digests; detects content changes with unchanged counts | #185 |
| 4 | Sequence inventory, configuration, last_value and is_called reconciliation | #187 |
| 5 | Runtime role least privilege, forced RLS and cross-tenant behavior | #188 |
| 6 | Signed, provider-neutral restore snapshot evidence | #191 |
| 7 | Machine-readable report, atomic local persistence and fail-closed promotion decision | #192 |
| 8 | Real PostgreSQL 16 custom archive, AES-256-GCM encryption/decryption, separate target restore and signed reconciliation | #195 |
| 9 | Post-restore content-tamper negative control; promotion blocked | #196 |
| 10 | Validated source snapshot capture under REPEATABLE READ / READ ONLY | #197 |
| 11 | Signed application-write and sequence-write quiescence attestations | #199 |

### Verification boundary

- The end-to-end drill uses separate source and target PostgreSQL 16 databases.
- The restored target is compared with signed source evidence for encrypted artifact digest/size, schema fingerprint, tenant row counts and content digests, audit-chain head, sequence state, runtime-role attributes and RLS.
- A post-verification data change with the same row count is detected by the row digest; the promotion gate blocks.
- Successful and blocked report artifacts are persisted locally with mode 0600, fsync and no-replace atomic publication.
- The latest PR #199 exact-head CI completed successfully across all six unique workflows: NEXORA CI, Security Checks, PostgreSQL 16 Integration, PostgreSQL Integration, Browser E2E and OIDC JWT Verification.

### External gates — not completed or certified

1. Production KMS/HSM signer and DEK provider, key custody, IAM, rotation, revocation and independent key audit. CI uses ephemeral test providers only.
2. Real remote immutable object storage/Object Lock, provider receipts, retention enforcement and interrupted multipart upload recovery.
3. Off-site/cross-region encrypted backups and separately controlled credentials.
4. Production write-freeze orchestration. The capture API requires explicit application-write and sequence-write quiescence attestations; these are not independently proven by the database. If writes cannot be paused, implement and validate exported PostgreSQL snapshot integration with pg_dump --snapshot.
5. Remote immutable persistence of restore reports and independent restore witness.
6. Independent Security, Risk and Database sign-offs.
7. Production workload RPO/RTO measurements, operational alerting and on-call drills.
8. Physical host power-loss, storage controller/cache failure and production filesystem durability testing.
9. A persistent production-like Staging environment and its real IAM/network/storage integrations.

**Final boundary:** Stage 3 is complete within the repository and CI scope. It does not certify production recovery, regulatory compliance, customer-data hosting, independent sign-off, or live trading. Paper Trading remains the permitted execution mode.

**Next engineering stage:** Stage 4 — Worker Supervision, Retry/Backoff, Quarantine/Dead-Letter, Lease Fencing, Recovery and graceful/hard shutdown.
