# Cloudflare R2 Control Plane Adapter — Design and Safety Contract

**Date:** 2026-12-22  
**Status:** read-only policy-verifier implementation in progress; remote provider integration NOT enabled  
**Architecture decision:** optional provider adapter only; NEXORA Backup Core remains provider-neutral.

## 1. Why R2 needs a dedicated adapter

R2 has three distinct API surfaces: Workers API, S3-compatible API and Cloudflare REST API. Bucket management and bucket-lock policy use the Cloudflare REST API; object upload/download uses the S3-compatible API. They must not be conflated.

The current NEXORA S3 provider expects a provider-returned object version identifier and sends S3 Object Lock retention/legal-hold headers when immutable mode is enabled. Cloudflare's published S3 compatibility matrix marks S3 bucket versioning operations and S3 Object Lock operations/headers as unimplemented. Therefore the existing S3BackupProvider must NOT be pointed at R2 unchanged and must not claim versioned-object or S3 Object Lock semantics on R2.

R2 instead provides a separate bucket-lock Control Plane API. Rules are prefix-scoped and protect existing and newly uploaded matching objects from overwrite/delete while the rule applies. A successful update replaces the entire lock-rule set. Cloudflare explicitly classifies this as destructive because removing or shortening rules weakens protection.

## 2. First implementation slice

The initial NEXORA adapter is deliberately read-only:

- CloudflareR2ControlPlaneClient: calls only GET /accounts/{account_id}/r2/buckets/{bucket_name}/lock over HTTPS.
- R2BucketLockPolicyVerifier: verifies that an enabled rule matches the exact normalized NEXORA object key and guarantees at least the requested retention duration.
- Supports Age, Date and Indefinite conditions; rejects malformed, unknown or insufficient matching rules.
- Enforces a configured NEXORA backup prefix and rejects unsafe keys. Instantiate the verifier with a tenant-specific prefix (for example, nexora/backups/{tenant_id}/) to bind a request to one tenant; the global backup prefix is not a tenant authorization boundary.
- Produces a deterministic SHA-256 digest of the complete policy response and a record of matching rule IDs for audit.
- Fails closed on HTTP/transport failure, unsuccessful API response, missing rules, malformed conditions or insufficient retention.
- No bucket creation, policy mutation, lifecycle mutation, object upload, object deletion or billing operation is implemented.

The code uses the standard library only and allows a fake transport for deterministic tests. The production API token is supplied at runtime; it is never stored in source code or committed.

## 3. Security boundary and permissions

The control-plane verifier requires a token that can read bucket configuration. Cloudflare documents that Object Read/Object Read & Write tokens are for the S3-compatible API and are not accepted by the Cloudflare REST API. The Control Plane token must be a separate, least-privilege Admin Read only credential if the account's permission model allows the required read. Upload workers must not possess Admin Read & Write.

Policy mutation is not part of this adapter. A future administrative workflow, if ever approved, must:
1. Read the complete current policy.
2. Preserve every existing rule and reject any removal, disablement, prefix narrowing or retention shortening.
3. Produce a reviewed policy diff and canonical digest.
4. Require a separate authorized human administrator and dual control.
5. Apply the complete replacement payload only after explicit approval.
6. Read back the entire policy and verify exact expected semantics.
7. Emit immutable audit evidence containing actor, approval, old/new digest and provider response.

Because the API replaces the whole policy and no compare-and-swap behavior is assumed, NEXORA must not perform automatic concurrent policy mutation. A policy administrator can still weaken the policy outside NEXORA; this is why IAM separation, alerting and periodic read-back are required.

## 4. Object storage design implications

R2 supports conditional PutObject with If-None-Match: * and documents atomic create-only behavior. That is useful for preventing accidental key replacement. However:
- R2's S3 API compatibility matrix marks S3 Object Lock headers as unsupported.
- R2's S3 API compatibility matrix marks S3 bucket versioning APIs as unsupported.
- NEXORA's current generic receipt requires a version_id. An R2 object key is not an S3 version ID.

Therefore a separate R2 object adapter is still required. It must use unique non-reusable object keys, conditional creation, NEXORA-side encryption and SHA-256, read-after-write verification, and the Control Plane retention proof. Before implementation, the generic backup receipt contract must be extended to distinguish a provider version ID from a stable immutable object identity. It is unsafe to fabricate a version ID.

R2 Bucket Lock retention must be checked for the exact object key before upload and read back after upload. The uploader cannot prove future retention if an administrator later removes the rule; the production trust model therefore requires separate control-plane IAM and ongoing policy drift detection. A local policy check alone is not a permanent guarantee.

## 5. No-cost eligibility — decision as of 2026-12-22

Cloudflare currently lists a monthly R2 Standard free allowance of 10 GB-month storage, 1 million Class A requests and 10 million Class B requests. Usage above those allowances is billable; Infrequent Access has no free allowance and adds retrieval fees. Billing units are rounded up.

Cloudflare's R2 authentication documentation also states that R2 must be purchased before an R2 API token can be generated. Consequently, the public free allowance does not prove that this user's account can activate R2 API credentials without a purchase, billing setup or payment method. No account was accessed and no purchase, bucket, token, subscription, upload or remote write was attempted.

**Decision:** keep R2 integration disabled until the owner independently confirms that account activation and token creation require no payment method, subscription, chargeable commitment or paid plan. No paid activation is authorized.

## 6. Required test plan

### Unit tests with fake Control Plane transport
- Exact account/bucket URL and Bearer header construction.
- Valid Age, Date and Indefinite retention rules.
- Prefix matching and cross-tenant/nonmatching prefix rejection.
- Insufficient retention, disabled rule, empty policy, malformed JSON/schema and unknown condition rejection.
- Invalid IDs, unsafe object keys and naive timestamps.
- API failure, timeout, transport failure and missing authorization.
- Deterministic policy digest.
- Verify that only GET is ever issued and no mutation method exists.

### Local integration tests
- Use a local fake HTTP server or injected transport; no Cloudflare account required.
- Pair policy verification with SeaweedFS only for generic S3 object-path tests; SeaweedFS does not emulate Cloudflare Control Plane semantics.
- Test encrypted upload/download/decrypt using local S3-compatible storage, with policy evidence passed as a separate precondition.
- Negative cases must prove upload is blocked if policy is absent, insufficient, malformed or unreadable.

### Remote provider acceptance — currently blocked
Only after explicit no-cost account eligibility and owner approval:
- Read-only control-plane token, separate bucket-scoped S3 object token.
- Existing bucket inspection only; do not create or alter buckets in this phase.
- Read current bucket-lock rules and validate prefix coverage.
- Test create-only write and read-back on synthetic data, then delete only after retention policy and owner authorization permit it.
- Confirm actual provider-side lock behavior and policy drift detection.
- Independent restore into a separate trust domain.

## 7. Official Cloudflare references

- R2 API surfaces: https://developers.cloudflare.com/r2/api/
- R2 bucket locks: https://developers.cloudflare.com/r2/buckets/bucket-locks/
- Get lock rules: https://developers.cloudflare.com/api/r2/buckets/locks/methods/get/
- Replace lock rules (destructive): https://developers.cloudflare.com/api/r2/buckets/locks/methods/replace/
- R2 S3 compatibility matrix: https://developers.cloudflare.com/r2/api/s3/api/
- Conditional operations: https://developers.cloudflare.com/r2/api/s3/conditional-operations/
- R2 token requirements and permissions: https://developers.cloudflare.com/r2/api/tokens/
- R2 pricing/free allowance: https://developers.cloudflare.com/r2/pricing/

## 8. Acceptance decision

The read-only policy verifier can be accepted as a software component only after exact-head unit/security CI passes. It does not constitute a deployed R2 integration, provider-side immutable backup, independent restore, or Priority 8 closure.

Stage 6 and Priority 8 remain OPEN. Paper-only; Live Trading disabled.
