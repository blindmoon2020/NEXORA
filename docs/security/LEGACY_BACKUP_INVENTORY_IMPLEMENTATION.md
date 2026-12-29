# Legacy Backup Recovery — Inventory Implementation

**Branch:** `security/legacy-v1-recovery-inventory-2026-12-29`  
**Status:** Initial implementation — metadata-only; recovery/rewrap is not implemented.

## Scope

This change adds a metadata-only inventory reader for the historical v1 envelope. It:
- parses the bounded v1 header and rejects duplicate JSON keys;
- hashes encrypted bytes only;
- compares tenant and backup identity with independently supplied trusted manifest metadata;
- quarantines unknown, malformed, missing-manifest, and conflicting candidates;
- emits only non-secret identifiers and evidence fields.

It does **not** unwrap keys, decrypt payloads, create plaintext, migrate objects, or publish v2 artifacts. An eligible inventory record means only that metadata is consistent enough for a separately authorized recovery review.

## Security boundary

The normal backup decryptor is unchanged. No v1 fallback is registered in application runtime. The inventory module has no KMS dependency and does not return nonce or wrapped-key bytes. Production use requires an authorized recovery host, verified historical KMS semantics, and independent Security/Database/Operations approval.

## Tests

The accompanying tests cover valid metadata, trusted-manifest absence and mismatch, malformed/truncated envelopes, duplicate JSON keys, invalid manifest digest, and required source identity. These tests are software-level checks; they do not prove provider custody or successful recovery.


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
