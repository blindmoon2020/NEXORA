# ADR — PostgreSQL-backed source-rights Trust Registry and tamper-evident audit

**Date:** 2026-12-30  
**Status:** IMPLEMENTATION SLICE — PG16 VERIFIED — NOT PRODUCTION ACCEPTED  
**Branch:** `feat/p4-postgres-rights-python-atomic-storage-2026-12-31`  
**Parent:** PR #425, stacked on PR #424 authenticated source-rights gate

## Context

The previous `RightsTrustRegistry` is an in-memory reference implementation. It loses keys, approvals and revocation state on process restart and cannot serialize a revocation against a concurrent protected write. A durable PostgreSQL control plane is required before the source-rights gate can be considered production-capable.

## Schema introduced by migration 0037

All records are global governance records under `nexora_private` because source permissions apply to exact provider/dataset/series/territory scopes rather than to one customer tenant.

- `rights_trust_keys`: append-only Ed25519 public keys, reviewer identity, organization, authorized roles, independence and validity window. Private signing keys are never stored.
- `rights_approvals`: append-only signed attestation payloads and signatures, exact source scope, manifest SHA-256, reviewer provenance, key ID and monotonically increasing revision.
- `rights_key_revocations` and `rights_approval_revocations`: separate append-only revocation facts. Existing trust or approval records are never edited to mark them revoked.
- `rights_audit_events`: serialized event sequence with previous-event SHA-256 and event SHA-256. The audit payload contains identifiers and digests, not provider payloads or private keys.
- `active_rights_approvals`: read-only view excluding revoked keys/approvals and superseded revisions.

## Transaction and concurrency design

1. Writes enter through SECURITY DEFINER functions, not direct table DML.
2. Every administrative write requires a verified tenant context carrying `data_rights:admin`; the actor is obtained from the signed database context, not a caller-supplied actor parameter.
3. Approval creation and active lookup use the same transaction-scoped advisory lock for the exact provider/dataset/series/territory tuple. A newer revision cannot race an in-flight lookup.
4. Active lookup uses `lock_active_rights_approval(...)`, which locks the selected approval and trust-key rows `FOR SHARE` and returns the signed payload, signature and public key for application-side Ed25519 verification.
5. Key revocation locks the key row `FOR UPDATE`; approval revocation locks the approval row `FOR UPDATE`. These conflict with active lookup's row-share locks. The caller must keep the same PostgreSQL transaction open through signature verification and the protected write. That transaction boundary is the required TOCTOU control.
6. Each mutation and its audit append occur in one database transaction. A rollback removes both; a committed mutation cannot exist without its corresponding audit event.
7. The global audit chain is serialized with a transaction advisory lock to prevent concurrent writers from forking the chain.

## Audit integrity boundary

Triggers reject UPDATE, DELETE and TRUNCATE on all five registry/audit tables. Application roles have no direct DML privileges. The table owner is also subject to the triggers.

This is **append-only and tamper-evident against application-role and ordinary owner-level mutation**, not absolute immutability. A PostgreSQL superuser, database host administrator, compromised migration authority or physical storage administrator can still bypass database controls. Production acceptance therefore requires off-host signed/checkpoint anchoring of the audit head, independent backup/restore evidence, restricted DBA access and external monitoring.

## Deliberate limitations of this slice

- Migration 0037 and the Python `PostgresRightsTrustRegistry` adapter are implemented. `PostgresMarketObservationWriter.append_batch_with_rights` performs approval locking, Ed25519 verification, rights-policy checks and market-observation inserts on the same authenticated PostgreSQL transaction/connection. The existing `PublicSeriesCandleStore` / provider gateway path is not yet fully migrated.
- The database stores the exact signing payload and signature but does not itself verify Ed25519. The application must verify the signature using the returned public key before allowing the protected write.
- No real trust key, real approval, legal decision or provider licence is provisioned by this migration.
- No production ingestion, storage, display, redistribution, external-AI processing, backup retention or execution-price use is authorized.
- Audit anchoring outside the database and operational key custody remain open.

## PostgreSQL 16 acceptance tests

The integration test must prove:
- migration 0037 applies in the normal sorted migration sequence;
- signed `data_rights:admin` context is mandatory;
- key registration, approval insertion and revocation persist;
- exact-scope lookup returns the stored signed payload and fails closed after revocation;
- audit events are committed atomically with the state transition;
- the SHA-256 chain is continuous and recomputable;
- UPDATE/DELETE/TRUNCATE are rejected, including when acting as table owner;
- concurrent approval/revocation versus lookup is serialized before the protected storage write.

The exact tested source/test head `94f473df1fd5d22275934a33439de27b1e1f0c8d` passed six real PostgreSQL 16.16 Data Gateway tests: invalid signature, manifest drift, rights revalidation/expiry, expired trust-key validity, key revocation, same-transaction writer persistence and a two-connection revocation-versus-market-write race. The full CI [run 52921281093](https://github.com/blindmoon2020/NEXORA/actions/runs/52921281093) on that tested source/test head passed 3/3 jobs (1,375 passed, 192 skipped, 2 warnings; focused P4 70 passed; provider contracts 44 passed). The PG16 evidence artifact is `18311013156` with SHA-256 `d8068f04c8ecad545ad46267fc01f796fe765ca995617cc1779de78a6e3a6d60`; full P4 evidence artifact `18312070818` has SHA-256 `4ea38d4b1180e465c154665677bd7995aae755f6c58b30f4821e7397a803a4be`.

## Decision

Keep PR #425 Draft/open/unmerged until the existing PublicSeriesCandleStore/provider gateway is migrated, off-host audit-head anchoring is implemented, and independent Security, Database and qualified Legal/Data reviews are complete. P4 remains OPEN / NOT ACCEPTED.


## Verification update — 2026-12-30

Corrected tested code head: `8d57993916fa8fd27ad53b95fbba2c4bd2d91994`. GitHub Actions [run 52756598677](https://github.com/blindmoon2020/NEXORA/actions/runs/52756598677) completed successfully with all 3 jobs passing:

- Full suite: 1,375 passed, 189 skipped, 2 warnings.
- Focused P4 regression: 70 passed.
- Provider contract tests: 44 passed.
- PostgreSQL 16.16 integration: 3 passed, including the new durable rights registry test.
- PostgreSQL evidence artifact ID `18244120514`, SHA-256 `81b4f71e57fe79fa1f7971a20ba4821abb43612ef98ead29d9e8d9a93dcd948a`.

The first PG16 attempt exposed an ambiguous `key_id` reference in the PL/pgSQL lookup function. The query was qualified with alias `k`; the corrected head passed. The Python transaction-aware adapter, explicit two-session race tests, and off-host audit anchoring remain outstanding. This CI result is synthetic integration evidence, not independent security certification or production acceptance.
