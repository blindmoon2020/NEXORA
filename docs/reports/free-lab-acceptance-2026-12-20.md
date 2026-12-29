# NEXORA Free Lab Acceptance Report — 2026-12-20

## Scope

This report records reproducible engineering evidence for the free Linux + PostgreSQL 16 lab kit. All tests used disposable GitHub-hosted Ubuntu runners and synthetic data. No persistent cloud VM, customer database, broker connection, or live-trading environment was provisioned.

- Repository: `blindmoon2020/NEXORA`
- Pull request: [#301](https://github.com/blindmoon2020/NEXORA/pull/301)
- Tested commit: `a1150b8f26c0c2f378ffbc8890d2d7d1b08fc670`
- Branch: `infra/free-linux-postgres16-lab-2026-12`
- PR state at report time: open, draft, not merged.

## Acceptance results

### Free Lab Kit workflow

Workflow run: [50611820470](https://github.com/blindmoon2020/NEXORA/actions/runs/50611820470) — **success**.

| Job | Result | Evidence |
|---|---|---|
| `postgres16-bootstrap` | PASS | Executed bootstrap on Ubuntu 24.04 runner; verified PostgreSQL 16, loopback-only TCP, readiness, service/cluster status; repeated bootstrap and checked pg_hba rules remain singular (idempotence). |
| `postgres-backup-restore` | PASS | PostgreSQL 16 service container; synthetic fixture; custom-format pg_dump; SHA-256; restore to a new database; restored row verification; refusal to overwrite an existing target. |
| `postgres-crash-recovery` | PASS | Initialized isolated PostgreSQL 16 cluster with fsync/full_page_writes/synchronous_commit; immediate-stop crash; restart; verified committed row survived and a new write succeeded. |
| `postgres-tenant-worker-acceptance` | PASS | Forced RLS; cross-tenant read isolation; cross-tenant insert rejection; worker DDL and excess privilege denial. |
| `shell-validation` | PASS | Bash syntax validation, ShellCheck, safe-listener assertions and secret-pattern scan. |

### Repository-wide pull-request workflows

All eight workflow runs for the tested commit completed successfully:

| Workflow | Run | Result |
|---|---:|---|
| Free Lab Kit | 50611820470 | PASS |
| PostgreSQL 16 integration | 50611820425 | PASS |
| CI | 50611820405 | PASS |
| Web E2E | 50611820419 | PASS |
| Stage 7 Worker smoke | 50611820348 | PASS |
| Security | 50611820356 | PASS |
| PostgreSQL integration | 50611820383 | PASS |
| OIDC verification | 50611820361 | PASS |

## Engineering interpretation

The CI evidence confirms the committed tests completed successfully on the declared GitHub-hosted environments. The Ubuntu bootstrap job also exercised installation/configuration and repeat execution on a disposable Ubuntu 24.04 runner. The crash drill validates PostgreSQL process-crash recovery semantics using `pg_ctl -m immediate`; it is not a hardware power-loss test.

The tenant fixture validates PostgreSQL RLS and database grants. It does **not** by itself prove that every NEXORA application path binds tenant context correctly, that pooled connections always reset context, or that privileged/bypass roles are unreachable. Application-level Paper event forgery/replay and cross-tenant handler tests remain separate acceptance requirements.

## Remaining gates — not passed by this report

1. Provision and independently validate a persistent Linux Staging host. No such host is currently provisioned.
2. Validate real host firewall/network policy and SSH access on the eventual host.
3. Complete tenant context propagation, connection-pool reset, privileged-role and application-level cross-tenant Paper event tests.
4. Complete encryption/key lifecycle and encrypted immutable offsite backup.
5. Demonstrate scheduled backup retention, independent restore witness, and measured RPO/RTO.
6. Complete monitoring, alerting, operational recovery, and failure-injection coverage beyond process restart.
7. Obtain independent Security, Risk and Database review/sign-off.
8. Keep live trading and production customer data disabled until all required gates are independently accepted.

## Funding decision

No paid service is authorized. GitHub-hosted CI is the current free engineering test environment, not persistent Staging. Any future paid compute, managed database, KMS/HSM, immutable backup, WAF/network edge, observability or licensed market-data spend requires a consolidated owner-approved funding packet with cost ceiling, data classification, residency, retention, RPO/RTO, exit plan and spending alerts.

## Quality statement

The requested 99% is treated as an engineering acceptance target, not a measured percentage. This report does not claim 99% platform completion, production readiness, HA, or an SLA. The passing results above are the actual evidence for this tested commit; remaining gates are explicitly listed rather than counted as passed.
