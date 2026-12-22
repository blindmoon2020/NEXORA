# Local-First, Portable Backup Testing Architecture

**Status:** implementation proposal accompanying the local S3 test harness  
**Default mode:** local disposable object storage; no remote provider calls

## Objective

Keep backup development and repeatable integration tests free of cloud credentials and payment dependencies while preserving a controlled path to a genuinely external S3-compatible restore target.

## Environment profiles

| Profile | Endpoint | Credentials | Data | Evidence boundary |
|---|---|---|---|---|
| Unit | injected S3 client / fakes | synthetic in-memory | generated | adapter logic only |
| Local integration | SeaweedFS 4.51 on loopback | fixed disposable local values | generated | real S3 API calls to local service |
| GitHub Actions integration | disposable SeaweedFS container | ephemeral synthetic values | generated | reproducible CI integration |
| External acceptance (future) | approved R2 or other S3 endpoint | GitHub Actions environment secrets | generated encrypted fixtures only | remote provider behavior after independent verification |

## Invariants

1. The application uses one provider interface; endpoint, bucket and credentials are configuration, not business logic.
2. HTTPS is mandatory for non-loopback endpoints. HTTP is allowed only for explicit loopback development.
3. Uploads use an immutable local snapshot so the bytes hashed are the bytes uploaded.
4. Backup receipts bind tenant, backup ID, object key, exact version ID, byte count, SHA-256 and provider-confirmed retention evidence.
5. Restore verifies tenant authorization, exact object version, ciphertext digest and authenticated decryption before publishing restored output.
6. No customer data or production credentials are used in local or CI integration.
7. A local S3-compatible success is never labeled as an external-provider or off-site disaster-recovery success.

## External acceptance gate

Before enabling an external endpoint:
- verify that the exact account feature and test volume remain within a confirmed free allowance; no billing activation, paid upgrade or overage authorization;
- provision distinct writer, restore-reader and retention-administrator identities;
- verify TLS, least privilege and provider-side retention policy by reading it back from the provider control plane;
- run upload, overwrite/delete denial, version-specific restore, ciphertext tamper rejection and authenticated decrypt tests;
- perform at least three separately recorded restore drills to an independently administered destination;
- record artifact hashes, timestamps, integrity results and measured RPO/RTO;
- obtain independent Security, Risk and Database/Operations review.

For Cloudflare R2, Bucket Lock is configured through the Cloudflare control plane. A successful S3 PUT or SeaweedFS Object Lock test does not prove that an R2 Bucket Lock policy exists or protects the object.

## Current implementation boundary

The local Windows Command Prompt runner is in `ops/local-s3/`. GitHub Actions already provisions a disposable SeaweedFS service for pull-request integration. The local runner and CI suite exercise the same existing tests, while retaining separate evidence labels.
