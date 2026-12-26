# Free-profile Staging Readiness — Evidence and Gaps

**Status:** Local preparation template only; persistent Staging is NOT provisioned or accepted.  
**Baseline:** ADR-0040 and `ops/staging/free/`.

## Existing repository assets

- PostgreSQL 16 Compose service bound to loopback `127.0.0.1:55432`, with a named local volume and health check.
- `.env.example` contains disposable local bootstrap placeholders only.
- `worker-roles.sql` creates NOLOGIN, non-superuser, NOBYPASSRLS, NOINHERIT capability roles and contains no credentials.
- `audit-runtime-security.sql` performs a read-only catalog/ACL audit for runtime roles, forced tenant RLS, SECURITY DEFINER ownership/search_path, private tenant-context protection, append-only evidence and narrow update grants.
- `runtime-security-audit.md` and `worker-roles.md` document the operator sequence and limits.

## Important scope gap

The current Compose file provisions PostgreSQL only. It does not deploy the NEXORA API, worker, identity provider, TLS ingress, secrets manager, KMS/HSM, external backup target, monitoring backend, alert receiver or on-call service. Therefore it is not a complete persistent Staging stack.

## Local-only verification sequence

1. Use a disposable local environment and a unique local-only password; never reuse production credentials.
2. Keep PostgreSQL bound to loopback. Do not expose port 55432 publicly.
3. Apply the reviewed migrations to PostgreSQL 16.
4. Apply the role provisioning SQL as bootstrap administrator.
5. Provision distinct local test LOGIN identities out-of-band; do not commit them.
6. Run the read-only runtime-security audit using a separate audit identity.
7. Run connection-level tests with separate tenant identities and verify cross-tenant read/write denial.
8. Run worker crash/restart, lease fencing and idempotency tests.
9. Run encrypted backup/restore only against a local synthetic target; preserve artifact hashes.
10. Tear down only disposable local resources after preserving test evidence.

A successful local run proves only that local profile. It does not prove a persistent Staging environment or independent review.

## Persistent Staging acceptance — currently open

- [ ] Named owner and separately administered environment.
- [ ] Dedicated PostgreSQL 16 instance and isolated network.
- [ ] TLS certificate and verified ingress/forwarded-header trust.
- [ ] Separate API, worker, operations, migration and audit identities.
- [ ] Secret injection from an approved secret manager; no secrets in repository or logs.
- [ ] Migrations and runtime catalog/ACL audit pass.
- [ ] Two independent tenant identities; zero cross-tenant leakage.
- [ ] API and worker deployment with health/readiness and restart evidence.
- [ ] Persistent vendor-neutral metrics, logs and traces with redaction.
- [ ] Alert delivery test to a named on-call owner.
- [ ] Encrypted off-host backup and separately administered PostgreSQL 16 restore.
- [ ] KMS/HSM custody, key rotation/revocation and recovery drills.
- [ ] Independent Security, Risk, Database/Operations and Privacy/Legal review.
- [ ] Witnessed incident and recovery exercise with evidence hashes.

## Cost and safety controls

No paid provider, account, bucket, KMS/HSM, billing activation or remote credential is created by these files. Stop before any action that requires a payment method, paid activation or chargeable usage. Provider free-tier eligibility and terms must be checked at the time of any future owner-approved experiment; never assume that a nominal free tier means zero total cost.

No real investor data, production secrets, customer assets, broker dispatch or live trading are permitted in this local profile.
