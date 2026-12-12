# Stage 5 — Tenant Isolation, Runtime Permissions and Audit Integrity

**Status: IN PROGRESS — initial remediation and red-team evidence.**

Baseline: `main` commit `8177e3ad81ed531d0fd9ce59004991cb826ffe38` (2026-12-12).
Working branch: `audit/stage5-tenant-runtime-audit-integrity`.
Pull request: #205.

## Scope and acceptance method

Stage 5 is accepted only after file-level review, adversarial PostgreSQL 16 tests, exact-head CI, regression tests and documentation. Passing tests that intentionally reproduce a weakness are recorded as findings, not as security acceptance. No 99% coverage or production security claim is made without a measured coverage report and independent evidence.

Acceptance areas:
1. Every tenant-owned table has ENABLE + FORCE RLS and tenant predicates on both USING and WITH CHECK.
2. Cross-tenant reads, writes, joins, FK paths, partition access and concurrent operations are tested using separate PostgreSQL roles/connections.
3. Runtime roles are NOLOGIN, NOSUPERUSER, NOBYPASSRLS, NOINHERIT, non-owner and have no unintended memberships or schema/table/sequence/function privileges.
4. UPDATE permissions are column-scoped; immutable business/evidence columns cannot be changed by workers or operations roles.
5. SECURITY DEFINER routines have fixed search_path and no default PUBLIC EXECUTE; explicit grants are narrowly scoped.
6. Audit evidence is append-only, chain-linked, transition-consistent, independently verifiable and protected against forged append, truncation, reordering and cross-tenant replay.
7. Approval, revocation, quarantine release, key lifecycle and kill-switch actions retain authenticated actor, authorization scope and evidence lineage.
8. Connection pooling, transaction rollback, missing/malformed context, stale context and process restarts cannot leak tenant context.
9. Exact-head PostgreSQL 16, Security, OIDC/JWT and regression workflows pass; skipped tests remain separately reported.

## Findings from the baseline review

| ID | Severity | Finding | Evidence / status |
|---|---|---|---|
| ST5-001 | High | `nexora.tenant_id` is a caller-settable PostgreSQL custom GUC. A shared role with table SELECT can replace it and read another tenant's rows. RLS therefore protects against accidental query omissions but is not an independent boundary against a compromised shared DB credential or arbitrary SQL under that role. | Reproduced by the explicitly named red-team test in PR #205. Not fixed. |
| ST5-002 | High | Worker role had direct INSERT on `outbox_audit`; the original trigger did not validate action/state correspondence or chain continuity. | Reproduced in PR #205. Remediated in PR #206 by removing direct INSERT and routing appends through a constrained SECURITY DEFINER function that validates event state, payload digest, lease/release evidence and serializes hash-chain appends. Awaiting exact-head CI. |
| ST5-003 | Medium/High | Worker and operations roles had table-wide UPDATE on `transactional_outbox`; operations had table-wide UPDATE on quarantine. This exceeds least privilege. | Remediated in PR #205 by revoking broad grants and granting only required update columns. Awaiting exact-head CI. |
| ST5-004 | Medium | PostgreSQL grants EXECUTE on new routines to PUBLIC by default unless revoked. A SECURITY DEFINER trigger routine did not have an explicit PUBLIC revoke in its original migration. | Remediated by migration 0020 in PR #205; runtime test checks all NEXORA SECURITY DEFINER routines. Awaiting exact-head CI. |
| ST5-005 | High (external) | A hash chain stored only in the same database is not tamper-proof against database superuser/schema-owner compromise; an attacker with sufficient privilege can rewrite the chain and its head. | Requires independently held signing key and off-database immutable/WORM anchor plus external verification. Not available in current free local/CI infrastructure. |

## Initial remediation in PR #205

- Migration `0020_stage5_security_definer_acl.sql` revokes PUBLIC privileges on all existing NEXORA SECURITY DEFINER functions/procedures.
- `ops/staging/free/worker-roles.sql` revokes previous broad grants and applies column-scoped UPDATE privileges:
  - Worker may update only state, availability, lease identity/expiry, attempt count, delivery timestamp and updated timestamp on outbox.
  - Operations may update only the same outbox lifecycle columns and quarantine release-attestation fields.
  - Neither role may update tenant identity, event identity, topic, payload, payload hash or immutable quarantine evidence fields.
- PostgreSQL role tests now inspect effective role attributes, ownership, memberships, column ACLs, forced RLS policies, PUBLIC EXECUTE and actual privilege failures.
- The outbox integration fixture now uses the same role provisioning SQL as the deployment template rather than broad test-only grants.

## Required next engineering slices

### A. Authenticated tenant context
Design and test a context assertion that cannot be forged by changing a custom GUC. Candidate designs:
- Transaction-bound signed tenant assertion (HMAC/signature checked by a narrowly owned database function, with key custody outside the application database), or
- Separate database identities/roles with a verified tenant binding.

The selected approach must account for connection pooling, transaction ID/backend binding, replay resistance, key rotation, local CI test keys and operational key custody. This is a sensitive authentication-boundary redesign and must be separately reviewed before production use.

### B. Validated audit append
Remove direct runtime INSERT on `outbox_audit`. Replace it with a narrowly scoped database append operation that:
- verifies authenticated tenant context;
- verifies event existence, payload digest and legal state/action correspondence;
- locks the per-tenant chain head and verifies the previous hash;
- computes the entry hash inside the trusted database routine;
- records release evidence digest and actor;
- rejects duplicate/invalid transitions and concurrent forks;
- exposes read/verify-only APIs to application roles.
Add adversarial tests for false delivery, forged worker/token, wrong payload hash, wrong previous hash, duplicate actions, concurrent writers and cross-tenant replay.

### C. Audit anchoring and reconciliation
Implement a verifier that checks every entry, sequence, predecessor, event state and evidence digest. Add independent export/anchor interfaces. Production-grade tamper evidence still requires an external WORM store or independently controlled signing key; local CI cannot prove this external property.

### D. Tenant isolation regression
After A, replace the red-team demonstration with negative tests that assert spoofed/malformed/replayed tenant assertions are rejected. Retain a regression test proving that an ordinary custom GUC change alone cannot alter the effective tenant context.

### E. Final acceptance
Run all applicable PostgreSQL 16, Security, OIDC/JWT, unit, integration and browser checks on the exact PR SHA. Record measured coverage only if a coverage artifact is produced. Do not count skipped tests as passed.

## Production boundary

No production tenant credentials, real KMS/HSM, external WORM audit anchor, independent Security sign-off or persistent Staging environment is connected. A successful CI result demonstrates behavior in ephemeral PostgreSQL 16 with synthetic fixtures; it is not independent production certification. Paper Trading remains the only permitted execution mode.


## Validated audit append — PR #206

- Migration `0021_validated_outbox_audit_append.sql` creates `nexora_audit_owner`, a NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT function-owner role with no table ownership or role memberships.
- Runtime and operations roles no longer have direct INSERT or sequence privileges on `outbox_audit`; they can only execute `nexora.append_outbox_audit`.
- The SECURITY DEFINER routine has a pinned search path, no PUBLIC EXECUTE, and validates the transaction-local tenant, event identity, payload digest, legal event state/action correspondence, lease identity for renewals, and release evidence for quarantine releases.
- A per-tenant advisory transaction lock serializes chain appends. The routine reads the current chain head, builds canonical JSONB hash material inside PostgreSQL, includes the release evidence digest, computes SHA-256 and inserts the immutable audit record.
- Duplicate terminal delivered/released entries and false action/state combinations are rejected.
- Python outbox and operations services now call the database append routine; they no longer calculate or insert audit chain entries directly.
- PostgreSQL 16 red-team tests assert direct INSERT is denied and a forged delivery append for a still-pending event is rejected. Existing integration tests exercise legitimate retry, delivery, renewal and release paths.
