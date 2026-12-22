# NEXORA No-Cost S3-Compatible Backup Test Environment

**Date:** 2026-12-22  
**Purpose:** Validate S3 API behavior without activating a paid cloud account or using customer data.

## Environment

The dedicated GitHub Actions workflow starts an ephemeral SeaweedFS server with ephemeral local data directory and runs an integration test using the optional `backup-s3` dependency. Credentials are synthetic, job-scoped values and are not production secrets.

The test creates an object-lock-enabled bucket, uploads synthetic encrypted-backup-shaped bytes with COMPLIANCE retention, reads provider metadata and the exact object version, downloads the bytes, verifies SHA-256 and size, and requires deletion of the retained object version to be rejected.

## What this proves

- The test runner can reach a live S3-compatible API.
- Bucket object-lock configuration can be requested and read back.
- The server returns a version identifier and retention metadata.
- Downloaded bytes match the expected SHA-256 and size.
- A retained object version rejects a version-specific delete request.

## What this does not prove

- No Cloudflare R2 or other external provider account is used.
- The object store is ephemeral and runs on the same CI host; it is not off-site, independent, durable backup storage.
- The test uses a synthetic root identity; it does not prove least-privilege IAM or tenant isolation.
- It does not prove provider durability, cross-region replication, production KMS/HSM custody, independent restore witness, or production RPO/RTO.
- SeaweedFS behavior is not evidence that Cloudflare R2 implements the same Object Lock API. R2 requires its own control-plane bucket-lock integration and separate provider test.

## Acceptance boundary

This environment is a free integration-test fixture only. The provider adapter and its security model must be reviewed separately before application use. Production Priority 8 remains OPEN until a separately administered off-site provider, independent restore target, human witness, and approved RPO/RTO evidence exist.


## Adapter implementation status (2026-12-22)

A first optional `S3BackupProvider` adapter has been added at
`src/nexora/storage/s3_backup_provider.py`. It lazily loads boto3, accepts an
injected S3 client for unit tests, derives tenant-scoped object keys, requires
an explicit version identifier, requests Object Lock retention, checks provider
metadata/size/digest after upload, and verifies tenant identity and downloaded
bytes before returning a receipt. Conditional object creation uses
`IfNoneMatch="*"` to prevent silent replacement of an existing backup key.

Coverage added:
- Fake-client unit tests for upload/download receipt verification, tenant-prefix
  rejection, source digest mismatch, unsafe identifiers and duplicate-key
  rejection.
- Live disposable SeaweedFS tests for Object Lock metadata and delete rejection.
- Live encrypted backup round-trip test using AES-256-GCM with an ephemeral,
  test-only KMS fixture, followed by S3 upload, versioned download, decryption,
  plaintext digest and byte-for-byte verification.

These tests are still pending on the current PR head until the exact-head
GitHub Actions runs complete successfully. Do not treat earlier green runs on
older commits as validation of the current head.

## Cloudflare R2 compatibility boundary

The adapter uses the generic S3 endpoint and credential configuration
(`NEXORA_S3_ENDPOINT`, `NEXORA_S3_REGION`,
`NEXORA_S3_ACCESS_KEY_ID`, `NEXORA_S3_SECRET_ACCESS_KEY`). R2's retention
policy must not be assumed to work through generic S3 Object Lock headers.
A future R2-specific provisioner must use Cloudflare's control-plane API to
create/read back Bucket Lock rules, and a separate live R2 acceptance workflow
must verify retention and deletion denial. No R2 credentials or account
resources are used by this branch.

## Independent restore and RPO/RTO status

No independent off-site restore or production RPO/RTO measurement has been
performed. A same-job disposable SeaweedFS container is a protocol test, not
an independent backup site. A valid drill still requires a separately
administered target, isolated restore credentials, authenticated source
evidence, a human witness independent of the implementer, and multiple timed
repetitions. Record incident declaration, last recoverable committed
transaction, restore start, database-ready time, validation-complete time,
and service-ready time. Calculate RPO from the incident reference to the
latest independently verified committed transaction; calculate RTO from
incident declaration to independently validated service-ready. Until those
conditions are met, operational Priority 8 remains OPEN.
