# S3 Backup Provider Security Review

**Date:** 2026-12-22  
**Base:** `49def05da94cbf555451e67283213312e695da22`  
**Review scope:** S3 adapter, provider-neutral receipt validation, unit tests, and disposable SeaweedFS integration workflow.  
**Disposition:** remediation branch adds fail-closed endpoint TLS validation. This is an engineering review, not an independent human Security approval.

## Findings

### S3-01 — Credential-bearing endpoint could use plaintext HTTP
- **Severity:** High
- **Evidence:** the adapter previously passed `NEXORA_S3_ENDPOINT` directly to boto3 while supplying access and secret keys. An accidental `http://` endpoint could expose signed requests and backup traffic to network observers or active intermediaries.
- **Remediation in this branch:** validate an absolute HTTP(S) endpoint; require HTTPS by default; reject userinfo, query strings and fragments; allow HTTP only with explicit `NEXORA_S3_ALLOW_INSECURE_ENDPOINT=1` opt-in for isolated local test fixtures.
- **Verification:** add unit coverage for HTTP rejection, explicit local opt-in, HTTPS normalization, and malformed/credential-bearing URLs. CI must pass on this branch before merge.
- **Operational rule:** never set the insecure opt-in in a shared, staging, or production environment.

### S3-02 — Upload digest is initially computed before the upload stream is consumed
- **Severity:** Medium
- **Evidence:** `put_immutable` hashes the source path and subsequently reopens it for upload. If another process mutates the source between those operations, metadata may describe the pre-upload bytes. The download path verifies the actual bytes, and the encrypted SeaweedFS round-trip test checks byte equality, but the generic upload receipt does not independently read back and hash every remote object.
- **Required follow-up:** upload from a private immutable snapshot (or an equivalent file-descriptor/locking design), and/or verify the exact returned object version by downloading and hashing it before issuing a trusted receipt. Add a mutation-race regression test.
- **Status:** open; do not claim upload-path race resistance until tested.

### S3-03 — Provider IAM and trust-domain separation are external controls
- **Severity:** High for production deployment; not a code defect by itself.
- **Evidence:** adapter documentation explicitly leaves bucket creation, versioning, Object Lock, IAM and administrative policy provisioning out-of-band. The CI fixture uses synthetic credentials and a single disposable server.
- **Required control:** separate backup-writer, restore-reader and retention-administrator identities; writer must not delete objects or shorten retention; independent administrator controls lock policy; preserve provider audit logs and policy read-back evidence.
- **Status:** not validated against a real provider.

### S3-04 — S3-compatible CI does not prove Cloudflare R2 retention semantics
- **Severity:** High for any R2 rollout.
- **Evidence:** SeaweedFS accepts S3 Object Lock requests. R2 requires its own Bucket Lock control-plane path; generic S3 Object Lock compatibility must not be assumed.
- **Required control:** dedicated R2 adapter/provisioner, read-back of Bucket Lock rules, object-to-policy evidence, and real remote restore acceptance.
- **Status:** design-only; no R2 account, bucket, token, or remote operation used.

## Existing controls observed

- tenant-scoped object keys and explicit version references;
- safe tenant/backup identifiers;
- conditional create to prevent silent key replacement;
- upload metadata/size and downloaded byte digest checks;
- fail-closed Object Lock evidence when required;
- temporary download file with restrictive permissions and atomic publication;
- encrypted AES-256-GCM SeaweedFS round-trip test;
- disposable CI credentials and no production/customer data.

## Acceptance boundary

This branch's tests are pending until GitHub Actions completes against its exact head. No independent human reviewer has signed this review. No Cloudflare R2 remote operation, off-site restore, independent witness, or production RPO/RTO measurement has occurred. Priority 8 remains OPEN.
