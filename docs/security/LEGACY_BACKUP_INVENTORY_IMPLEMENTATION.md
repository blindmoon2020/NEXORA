# Legacy Backup Recovery — Inventory Implementation

**Branch:** `security/legacy-v1-recovery-inventory-2026-12-29`  
**Status:** Metadata inventory and isolated local-file rewrap implementation; production migration remains blocked.

## Scope

This change adds a metadata-only inventory reader for the historical v1 envelope. It:
- parses the bounded v1 header and rejects duplicate JSON keys;
- hashes encrypted bytes only;
- compares tenant and backup identity with independently supplied trusted manifest metadata;
- quarantines unknown, malformed, missing-manifest, and conflicting candidates;
- emits only non-secret identifiers and evidence fields.

The inventory reader itself does **not** unwrap keys, decrypt payloads, create plaintext, migrate objects, or publish v2 artifacts. A separate recovery-only module now implements a testable local-file v1-to-v2 rewrap path. An eligible inventory record means only that metadata is consistent enough for a separately authorized recovery review.

## Security boundary

The normal backup decryptor is unchanged. No v1 fallback is registered in application runtime. The inventory module has no KMS dependency and does not return nonce or wrapped-key bytes. Production use requires an authorized recovery host, verified historical KMS semantics, and independent Security/Database/Operations approval.

## Tests

The inventory tests cover valid metadata, trusted-manifest absence and mismatch, malformed/truncated envelopes, duplicate JSON keys, invalid manifest digest, required source identity and strict header parsing. Separate rewrap tests cover GCM authentication failure, manifest mismatch, source digest binding, two-person approval verification, purpose/resource-bound v2 key generation, no-overwrite publication and absence of plaintext files. These are software-level checks; they do not prove provider custody or production recovery.


## CI evidence — initial implementation

The initial implementation commit `8c6938e41da271ce6315fe4492de77126469a44e`
passed both exact-commit workflows:
- NEXORA CI run `52457636323`: full suite 1,510 tests, 0 failures, 0 errors,
  186 skipped; focused P4 regression 49 tests, 0 failures/errors/skips.
- Security Checks run `52457636339`: unit tests, Python SAST, dependency
  vulnerability audit, secret scan, third-party license inventory, CycloneDX
  SBOM generation and evidence verification all succeeded.
- Full-suite evidence artifact `18118301299`, retained until
  `2027-01-28T05:36:21Z`. GitHub digest and independently downloaded archive
  SHA-256 both equal
  `a81a7ef40872f045edddb8a71658eca40041b0cf68cc3c58e5ae30520f8edb29`.
- The artifact manifest binds the test evidence to the exact commit above.

A subsequent source review found that Python treats `True == 1`, which meant a
Boolean version marker could pass the old equality check. The parser now
requires an actual integer version, UTF-8 JSON, and the exact v1 header field
set. Regression tests cover Boolean version markers, unknown fields and
non-UTF-8 input. These follow-up changes are on this PR branch and require a
fresh exact-head CI run; the earlier passing evidence does not certify the
newer commit.

## Rewrap readiness gate

The v1 format and its original decrypt path are present in `main`; the v2
implementation is currently on the separate KMS v2 PR branch. V1 KMS unwrap
uses the legacy provider contract (`tenant_id`, `key_id`, `wrapped_key`),
whereas the v2 branch binds unwrap to `tenant_id`, `key_id`, `wrapped_key`,
`purpose` and `resource_id`. The current repository does not yet evidence a
production KMS/HSM adapter or an approved recovery identity. The v2 PR is not
merged and its provider semantics are not an operational KMS attestation.

Therefore no plaintext-producing migration or object publication is enabled
by this inventory change. Rewrap remains blocked until the v2 contract is
reconciled onto the target base, an authorized KMS provider and recovery
identity are independently validated, and atomic publication/rollback,
immutable receipts, idempotency, quarantine and human approval are tested.


## Follow-up hardening — exact-head CI PASS

The strict-header regression update is verified on final branch head
`93e126e3dd16be44b277618164bab97a5fbe0f35`.

- NEXORA CI run `52464953313`: **1,327 passed, 186 skipped, 0 failed**;
  optional portfolio optimizer **6 passed**; focused P4 regression **49 passed**.
- Security Checks run `52464953340`: **PASS** — unit tests, Bandit Python
  SAST, pip-audit, secret scan, third-party license inventory, CycloneDX SBOM
  generation and evidence verification all completed successfully.
- Evidence artifact `18121272644`, expiry `2027-01-28T06:31:20Z`;
  GitHub digest and independently downloaded ZIP SHA-256 both equal
  `421bf0cff5a6c8e2d9bf4f0b32d730ae255bd4c634d07b236519fc10d7757f37`.
- Artifact manifest tested head and workflow SHA both equal
  `93e126e3dd16be44b277618164bab97a5fbe0f35`. The JUnit full-suite file
  contains 1,513 tests: 1,327 passed and 186 skipped. The skips are mainly
  PostgreSQL-dependent tests without `NEXORA_TEST_POSTGRES_DSN`; dedicated
  PostgreSQL 16 acceptance is a separate workflow and is not implied here.

The PR remains open and unmerged pending independent review. This CI result
validates repository tests and static security checks only; it does not
authorize production inventory, legacy key unwrap, plaintext creation, rewrap,
or backup publication.


## Isolated v1-to-v2 rewrap implementation

`src/nexora/security/legacy_backup_rewrap.py` now provides a separate
recovery-only local-file rewrap path. It is not imported by the normal backup
runtime and does not add v1 fallback behavior to the regular decryptor.

The algorithm:
1. Requires an independently supplied `TrustedBackupManifest`, the expected
   encrypted source byte count and SHA-256 from the inventory, source object
   locator/version, and two distinct approval records.
2. Calls an injected `RecoveryApprovalVerifier`; no default or permissive
   verifier is supplied. The verifier is responsible for authenticating both
   approvers, expiry, scope and separation of duties.
3. Unwraps the historical v1 DEK through a legacy KMS interface and obtains a
   fresh v2 DEK with explicit `tenant_id`, `purpose=backup:<backup_id>` and
   `resource_id=<backup_id>`.
4. Streams v1 AES-256-GCM plaintext in bounded memory directly into a v2
   AES-256-GCM temporary ciphertext file. No plaintext temporary file is
   created. The v1 authentication tag and trusted plaintext size/SHA-256 must
   validate before publication.
5. Publishes with same-filesystem no-replace linking and cleanup on publication
   failure. The original source is never deleted or overwritten. A non-secret
   receipt is returned with source/destination hashes, key identifiers,
   manifest ID and approval IDs.

### Explicit limitations — not production recovery

- This is a local-file algorithm and test harness, not a remote object-store
  migration worker. It does not publish to S3/R2 or verify provider version IDs,
  object lock, retention, remote read-after-write or independent object custody.
- The receipt is returned to the caller but is not yet durably written to the
  append-only audit/receipt store. Durable idempotency, replay handling,
  quarantine persistence, resumable batches and migration progress tracking
  remain unimplemented.
- No production legacy KMS adapter, purpose-bound v2 KMS/HSM adapter or
  cryptographic human-approval verifier is supplied. CI uses test-only
  providers and a test approval verifier.
- No real backup has been read, unwrapped, decrypted, rewrapped or published.
  No plaintext has been created. Production use remains prohibited pending
  independent Security/Database/Operations approval and a separately
  authorized recovery environment.

## Rewrap implementation CI evidence

Exact tested head:
`fb9f97687daa8761a88aa4f8b3cdec03cdd9791b`.

- NEXORA CI run `52465771415`: **1,335 passed, 186 skipped, 0 failed**;
  optional optimizer **6 passed**; focused P4 suite **49 passed**.
- Security Checks run `52465771421`: **PASS** — unit tests, Bandit SAST,
  dependency audit, secret scan, license inventory, CycloneDX SBOM and
  evidence verification all succeeded.
- Artifact `18121172218`, expiry `2027-01-28T06:37:10Z`. GitHub digest and
  independently downloaded ZIP SHA-256 both equal
  `cb0e79993e22e9e99ba68ce216f82f3a996acad3366c25bec11b6c25b11b437a`.
- Artifact manifest tested head and workflow SHA both equal the exact commit
  above. Full JUnit: 1,521 tests, 1,335 passed, 186 skipped, zero failures.
  Skips are primarily generic-CI PostgreSQL tests without a configured DSN;
  PostgreSQL 16 acceptance remains a separate workflow.
