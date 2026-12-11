# Priority 7 Operational Evidence Pack — Draft

**Evidence cut-off:** 2026-12-11  
**Repository:** `blindmoon2020/NEXORA`  
**Scope:** PostgreSQL approval controls, worker recovery, and readiness gaps for independent Security, Risk, and Database review.

> Status: draft evidence inventory. This is not an independent audit opinion, production acceptance, or Staging sign-off. All database evidence below comes from ephemeral GitHub Actions PostgreSQL 16 service containers with synthetic fixtures.

## 1. Verified source changes

| Change | Source head | Merge commit | Result |
|---|---|---|---|
| PostgreSQL approval revoke/consume race regression (PR #159) | `d9be53073ef73010b80ac2d55d53a23c6aeed4e4` | `25aafc8af32f9e5f0e5b0453a9b1a1e9665f045c` | Merged after all six workflows passed |
| Tenant-admin approval and paper-order E2E (PR #160) | `d8be0a49a6a6749abb36704dc1090c073bd3fbfb` | `579b2f9380f50d2d94ee00db2dddf0a1ec5829b5` | Merged after all six workflows passed |

## 2. CI evidence

### PR #159 — commit `d9be53073ef73010b80ac2d55d53a23c6aeed4e4`

All six PR workflows completed successfully:

- NEXORA PostgreSQL Integration — run `48725618096` (run #945)
- PostgreSQL 16 Integration — run `48725618108` (run #139)
- NEXORA CI — run `48725618123` (run #1454)
- NEXORA Security Checks — run `48725618252` (run #1245)
- NEXORA OIDC JWT Verification — run `48725618170` (run #855)
- NEXORA Browser E2E — run `48725618129` (run #558)

The PostgreSQL integration job log confirms that `tests/test_postgres_approval_races.py` was included in the pytest command. The race tests use two independent PostgreSQL connections and assert both serialization outcomes: revocation wins, or consumption wins.

### PR #160 — commit `d8be0a49a6a6749abb36704dc1090c073bd3fbfb`

All six PR workflows completed successfully:

- NEXORA PostgreSQL Integration — run `48726964666` (run #947)
- PostgreSQL 16 Integration — run `48726964599` (run #141)
- NEXORA CI — run `48726964616` (run #1456)
- NEXORA Security Checks — run `48726964685` (run #1247)
- NEXORA OIDC JWT Verification — run `48726964650` (run #857)
- NEXORA Browser E2E — run `48726964594` (run #559)

The first run on the prior PR #160 head failed because the test fixture supplied a decision hash inconsistent with the signed approval subject. The mismatch was corrected in the exact head above, and the PostgreSQL Integration job then completed successfully.

## 3. Approval and order-control evidence

The PostgreSQL integration suite exercises:

- Authenticated tenant-scoped initiator and role/scope checks.
- Signed-approval evidence validation through an injected verifier interface.
- Active risk-officer membership validation for the approver.
- Tenant-admin revocation through the authenticated identity boundary.
- Denial of revocation by a portfolio manager lacking the revoke scope.
- Rejection of order creation using a revoked approval.
- Atomic consumption of a separate valid approval with insertion of a pending paper order.
- Approval-to-tenant, portfolio, instrument, decision-hash, and action-scope binding.
- Immutable audit event checks and replay/rollback controls.

**Cryptographic limitation:** the integration fixture uses a deterministic verifier double accepting `verified-test-signature`. This proves the service boundary and persistence contract, not production key custody, HSM/KMS integration, certificate rotation, or independent cryptographic validation.

**Execution limitation:** all created orders are paper orders. No broker dispatch or live trading is enabled or tested.

## 4. Worker crash/restart evidence

PostgreSQL 16 Integration run `48726964599` completed successfully and executed `python -m pytest -q tests/test_postgres_outbox.py`. The job log shows all 11 tests passing.

The suite includes a process-level crash case: a child worker commits a lease and exits abruptly; after lease expiry, a replacement worker reclaims the event with a new lease token; the old token is rejected for acknowledgement, while the replacement token can acknowledge. Other tests cover independent concurrent claims, lease renewal, retries, audit immutability, tenant RLS, and transaction rollback.

This is CI process-level recovery evidence, not proof of a deployed supervisor, container orchestration, host reboot recovery, or production worker SLO.

## 5. Data Gateway and TLS status

Existing `DataGateway` and `tests/test_data_gateway_security_probes.py` validate provider-boundary behavior: freshness, range, empty observations, future timestamps, duplicates, out-of-order rows, and fail-closed quality rejection.

The current Gateway is an in-process Python provider boundary; the inspected repository does not establish a deployed HTTP ingress or outbound HTTP market-data adapter. Therefore:

- No deployed HTTPS endpoint has been probed.
- No TLS certificate chain, hostname, protocol/cipher policy, proxy-header trust, or plaintext downgrade test has been accepted for Staging.
- The local PostgreSQL CI service is not configured as a TLS deployment test.

**Status:** TLS/Gateway deployment acceptance remains open.

## 6. PostgreSQL Backup/Restore and RPO/RTO

The reviewed staging blueprint is design/template only. The current backup helper is not evidence of PostgreSQL `pg_dump`/`pg_restore` recovery.

No PostgreSQL backup artifact was restored in the recorded runs. No timed restore drill, WAL/PITR recovery, backup encryption/key custody verification, or independent restore validation was performed.

| Metric | Measured result |
|---|---|
| Backup duration | Not measured |
| Restore duration | Not measured |
| RPO | Not measured |
| RTO | Not measured |
| Backup integrity after restore | Not tested |
| PITR/WAL recovery | Not tested |

Do not publish target or achieved RPO/RTO values until a controlled PostgreSQL 16 backup/restore drill records start/end timestamps, recovery point, row-level invariants, schema/migration state, audit-chain integrity, and independent verification.

## 7. Independent review and Staging acceptance

The following sign-offs are **not present** and must be completed by independent reviewers:

- Security: identity, token validation, signing-key custody, TLS/edge, least privilege, RLS, audit immutability, secrets, and threat-model review.
- Risk: approval separation of duties, risk-gate fail-closed behavior, kill-switch interaction, paper-order admission, and operational risk limits.
- Database: migration safety, role grants, RLS, backup/restore, PITR, integrity, measured RPO/RTO, and recovery runbooks.

No persistent Staging environment has been deployed or accepted. The repository's Free Staging Compose profile is a local PostgreSQL template; GitHub Actions service containers are ephemeral CI, not a persistent Staging environment.

## 8. Required closure evidence

1. Deploy an isolated Staging profile with TLS-enabled ingress and PostgreSQL TLS enforcement; run positive and negative certificate/hostname/plaintext probes.
2. Run Worker supervisor/container restart and host/process termination drills against PostgreSQL 16; capture lease and queue metrics.
3. Execute encrypted PostgreSQL backup, restore to an isolated target, and PITR/WAL drill; capture actual timings and recovery point.
4. Verify post-restore schema version, row counts, tenant isolation, approval state, immutable audit integrity, outbox/inbox idempotency, and reconciliation invariants.
5. Obtain signed independent Security, Risk, and Database reviews with findings and remediation references.
6. Obtain formal Staging acceptance only after all blocking findings are closed.

## 9. Evidence links

- [PR #159](https://github.com/blindmoon2020/NEXORA/pull/159)
- [PR #160](https://github.com/blindmoon2020/NEXORA/pull/160)
- [GitHub Actions](https://github.com/blindmoon2020/NEXORA/actions)
- [Issue #155 — operational acceptance gaps](https://github.com/blindmoon2020/NEXORA/issues/155)
- [Staging blueprint](../STAGING_BLUEPRINT_FREE_AND_PAID.md)
