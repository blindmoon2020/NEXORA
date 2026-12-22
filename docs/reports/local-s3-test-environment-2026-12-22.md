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
