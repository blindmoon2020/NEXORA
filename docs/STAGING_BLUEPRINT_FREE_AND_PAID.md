# NEXORA Staging Blueprint — Free and Paid Tracks

**Status:** design and repository templates only; no cloud resources have been provisioned.
**Scope:** isolated non-production Staging for Priority 7 acceptance and subsequent P1–P8 validation.
**Safety:** synthetic tenants and synthetic market observations only. Paper workflow only. No broker credentials, customer PII/KYC, production signing keys or live execution.

## 1. Design decision

Maintain one application image, migration chain, configuration contract and acceptance suite across two deployment profiles:

- **Free track (now):** developer workstation PostgreSQL 16 and ephemeral PostgreSQL 16 service containers in GitHub Actions. This is the zero-cost baseline. A persistent, always-on, secure hosted PostgreSQL service is not assumed to be available for free.
- **Paid track (later):** isolated cloud account/project and private network, managed PostgreSQL 16, private application/worker runtime, managed secrets/KMS, encrypted immutable backups, TLS edge, monitoring and alerting. AWS is the reference mapping below; equivalent Azure/GCP services can implement the same contracts.

Do not allow the free track to become a customer-data environment. Free-tier services can sleep, change limits, delete data or prohibit commercial use. Re-check provider terms, retention and data-processing terms before any use.

## 2. Environment separation

| Environment | Purpose | Data | Credentials | Availability |
|---|---|---|---|---|
| Local Free | developer integration and migration work | synthetic only | local disposable passwords | on demand |
| CI Free | deterministic PR tests against PostgreSQL 16 | synthetic fixtures | ephemeral job secrets | per workflow |
| Remote Free (optional) | short-lived smoke test only if a genuinely suitable free service exists | synthetic only | short-lived scoped secrets | best effort; never required |
| Paid Staging | deployment acceptance, worker/gateway and recovery drills | synthetic tenants; approved public data only if rights verified | managed secret store; separate staging keys | controlled |
| Production | separate future environment, not part of this task | customer data only after governance approval | separate KMS/IAM and credentials | not provisioned |

No shared database, credentials, storage bucket, signing key, network or backup namespace between Staging and Production.

## 3. Free Staging profile

### 3.1 Local PostgreSQL 16

The repository includes `ops/staging/free/compose.yaml` and `.env.example`. It binds PostgreSQL only to loopback at port 55432, uses a named volume and health check, and requires the operator to create a local `.env`. Do not commit `.env`.

On Windows 10:
1. Prefer Docker Desktop only if the installed Windows build and virtualization support it. Otherwise install PostgreSQL 16 locally or use a compatible Linux/WSL2 environment.
2. Copy `.env.example` to `.env`; set a unique disposable password.
3. Run `docker compose -f ops/staging/free/compose.yaml up -d`.
4. Confirm health before applying the repository's approved PostgreSQL migrations using the documented migration runner. Do not hand-run guessed SQL or run production migrations against this database.
5. Run the existing PostgreSQL integration suite using the repository's documented test command and record commit SHA, PostgreSQL version, passed/failed/skipped counts.
6. Destroy the environment with `docker compose -f ops/staging/free/compose.yaml down -v` only when the local test data is disposable.

The compose file intentionally does not invent a production runtime role or execute migrations automatically. Provision the actual least-privilege role through the reviewed migration/bootstrap path already used by NEXORA, then verify its effective grants, memberships, ownership and RLS behavior.

### 3.2 GitHub Actions

Use a PostgreSQL 16 service container for pull-request integration tests. Each job gets an isolated ephemeral database; credentials are generated for the job and discarded at completion. Pin action versions to reviewed immutable commit SHAs in the actual workflow. Run migrations using the repository's real migration command, then execute the existing PostgreSQL 16 tests. Keep the current required workflows; this blueprint does not replace or weaken them.

Public-repository GitHub-hosted Actions may be available without a paid plan subject to GitHub's current usage limits and policy. Confirm the repository's Actions settings and quota. CI service containers are not persistent Staging and cannot prove deployed gateway, TLS, worker supervision or backup restoration.

### 3.3 Free-track exit criteria

- PostgreSQL 16 version captured and healthy.
- Migrations apply from a clean database and from the supported prior schema.
- Application/worker role is non-superuser, NOBYPASSRLS, NOINHERIT, not a tenant-table owner and has no unintended role memberships.
- FORCE RLS verified with two synthetic tenant identities; cross-tenant read/write leakage is zero.
- Approval target binding, expiry, revocation, same-key replay, different-key replay, kill-switch race and rollback tests pass.
- Worker lease expiry/reclaim, stale-token rejection, process restart and DB-local idempotency tests pass.
- All required checks pass on exact PR head and post-merge main. Skipped tests are reported separately, never counted as passed.
- Test evidence includes SHA, PostgreSQL version, commands, workflow URLs and test counts.

Free track does **not** satisfy external independent review, production KMS, persistent encrypted backups, measured RPO/RTO or deployed edge/TLS acceptance.

## 4. Paid Staging reference architecture

### 4.1 Network and runtime

Reference AWS mapping (provider-neutral interfaces must remain in NEXORA):
- Separate AWS account or isolated project for non-production.
- VPC across at least two availability zones; private subnets for PostgreSQL and app/worker tasks; no public database endpoint.
- Managed PostgreSQL 16 (for example RDS PostgreSQL) with encryption at rest, TLS required, automated backups and point-in-time recovery. Private security-group ingress only from approved app/worker security groups.
- Container registry for immutable, SHA-tagged images; private container runtime (for example ECS Fargate) for API and outbox worker as separate services/tasks.
- Public edge only where required: managed load balancer + WAF, TLS certificates, strict forwarded-header trust, request-size/rate limits. Admin endpoints remain private/VPN or identity-aware.
- Managed secret store for database credentials and API secrets; KMS-backed envelope encryption and key rotation. Signing keys are non-exportable and accessed through a managed KMS/HSM interface; no local key fallback.
- Encrypted object storage with versioning and retention/Object Lock for backup exports and audit evidence. Cross-account or separate security boundary for backup custody.
- Central logs/metrics/traces, security audit export, alerts and incident runbooks.

Azure equivalents: Azure Database for PostgreSQL Flexible Server, Container Apps/AKS, Key Vault, Blob immutable storage, Monitor. GCP equivalents: Cloud SQL for PostgreSQL, Cloud Run/GKE, Secret Manager/Cloud KMS, retention-locked Cloud Storage, Cloud Monitoring. Select a provider only after regional availability, residency, pricing, contractual terms and recovery requirements are reviewed.

### 4.2 Required isolation

- Separate Staging VPC/project, database, KMS key hierarchy, secrets, buckets, service identities and DNS from Production.
- Separate tenant test fixtures; no production database snapshots or copied customer records.
- Database uses private connectivity and TLS certificate validation; reject plaintext and untrusted proxy headers.
- API and worker use distinct least-privilege identities where practical. Worker cannot alter approval evidence, bypass RLS, own tenant tables or access unrelated tenants.
- Human approval and kill-switch remain mandatory. Staging signing keys and approval trust roots are never promoted to Production.
- No broker connectivity or live-order adapter.

### 4.3 Resilience and observability

- Automated encrypted backups plus immutable/off-account copy; point-in-time recovery enabled.
- Perform witnessed restore to an isolated target; verify backup manifest, cryptographic integrity, migration compatibility and tenant scope.
- Measure actual RPO and RTO from a timed failure/restore exercise. Targets must be agreed by the product owner; do not invent achieved values.
- Monitor database availability/connections/replication/storage, worker lease age/retries/dead-letter depth, outbox lag, API latency/error rates, auth denials, kill-switch transitions and audit export failures.
- Alert on stale workers, expired leases, repeated retries, DLQ growth, RLS/auth failures, unexpected role changes, backup failures and disabled security controls.
- Keep runbooks for halt, credential rotation, key revocation, worker drain/restart, restore, incident response and rollback.

## 5. Cost and procurement guardrails

The Free track has a target spend of **USD 0**. Local hardware and internet costs are excluded. Do not add paid APIs, hosted databases or cloud resources without explicit budget approval.

The Paid track is intentionally unpriced until region, instance size, storage, backup retention, traffic, log volume, availability and recovery objectives are selected. Obtain a monthly estimate covering database compute/storage/IO, app compute, load balancer/WAF, NAT/egress, KMS operations, secrets, backup storage, logs/metrics and support. Apply budget alerts and hard usage limits where supported. No automatic resource creation or subscription is authorized by this design.

## 6. Deployment and acceptance sequence

1. Validate local compose template and run PostgreSQL 16 migration/integration tests.
2. Add/verify a dedicated GitHub Actions PostgreSQL 16 service job without changing existing required-check semantics.
3. Create a disposable remote Staging only after a provider and security review; deploy immutable image by commit SHA.
4. Verify runtime identity, RLS, approval/replay/revocation, kill-switch races and worker crash/recovery.
5. Verify deployed edge/TLS/auth/rate limits and gateway data rejection.
6. Run migration upgrade and rollback/restore drill.
7. Run encrypted backup and witnessed restore; record measured RPO/RTO.
8. Obtain independent Security, Risk and Database reviews against the exact deployed commit and evidence pack.
9. Keep Issue #147 and #155 open until every applicable acceptance item is evidenced and reviewed.

## 7. Required evidence pack

For every run, preserve: environment ID (no secrets), deployment/image SHA, database version, migration version/checksum, runtime role attributes/grants, RLS policy inventory, test command and results, CI run URLs, redacted logs, gateway TLS report, worker recovery report, backup manifest, restore witness, measured RPO/RTO, reviewer scope/findings/sign-off and unresolved exceptions.

Never commit passwords, tokens, private keys, customer data or unredacted connection strings. Use GitHub Actions secrets only for CI; use a cloud secret manager for deployed Staging. Rotate any credential that is accidentally exposed.

## 8. Current implementation boundary

This commit adds a design and local PostgreSQL template only. It does not provision cloud infrastructure, deploy a gateway or worker, configure a paid provider, run a real Staging restore, or obtain independent sign-off. Priority 7 remains open until the deployed evidence and independent reviews are attached to Issue #147/#155.
