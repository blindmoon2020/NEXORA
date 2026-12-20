# NEXORA Infrastructure Funding Gates

**Policy:** complete engineering preparation and free-tier validation first. Do not activate a paid resource until the owner approves a consolidated funding decision.

## Available at no incremental infrastructure cost (subject to account limits)

| Capability | Current route | Limitation / acceptance boundary |
|---|---|---|
| Linux CI runner | GitHub-hosted Ubuntu runner for this public repository | Ephemeral per job; no persistent state or customer Staging |
| PostgreSQL 16 integration | GitHub Actions PostgreSQL 16 service container | Disposable synthetic database; CI evidence only |
| Persistent Linux lab | OCI Always Free eligible VM, if capacity is available | Single VM, single region, account/home-region eligibility; no SLA or HA |
| PostgreSQL 16 lab | Self-managed PostgreSQL 16 on the free VM | Operator-maintained; local/SSH-tunnel access only |
| Hosted DB fallback | Supabase Free / Neon Free | Quotas, inactivity pause/scale-to-zero; not a persistent Worker Staging guarantee |
| Local backup/restore smoke | pg_dump custom archive + SHA-256 + disposable restore scripts | Unencrypted, synthetic data only; not production backup |

## Funding-required or funding-likely capabilities

Do not procure these until architecture, retention, workload and security requirements are approved.

1. **Persistent compute with an SLA:** dedicated Linux host or managed compute when free capacity, reliability or support is inadequate.
2. **Managed PostgreSQL / HA:** production-grade backups, point-in-time recovery, replicas, multi-zone failover and support.
3. **Key custody:** managed KMS/HSM, key rotation, access audit and recovery controls.
4. **Backup resilience:** encrypted offsite immutable/object-locked storage, cross-region copy and independent restore witness.
5. **Network edge:** private networking/VPN, managed WAF/reverse proxy, DDoS controls and managed TLS lifecycle.
6. **Observability and incident response:** durable logs, metrics, alert routing, uptime monitoring, on-call ownership and retention.
7. **Independent assurance:** external penetration testing, security review, database recovery witness, operational resilience and compliance assessments.
8. **Licensed market data:** only when provider terms, redistribution rights, geography, latency and budget are approved.

## Funding decision packet — required before any paid activation

- Business purpose and environment owner.
- Exact service, region, sizing and data classification.
- Monthly and annual cost ceiling, including bandwidth, snapshots, backups, logs, taxes and overage.
- Free-tier exhaustion trigger and migration/exit plan.
- Data residency, retention, deletion and encryption requirements.
- Backup/restore objectives (RPO/RTO) and witnessed recovery evidence.
- Security, Risk and Database approvals.
- Human approval of billing activation; spending alerts and quotas configured before deployment.

## Prohibited shortcuts

- No automatic upgrade from Always Free to a paid account to resolve capacity errors.
- No live trading or broker connectivity in this lab.
- No customer or personal data in free-tier experiments.
- No public PostgreSQL listener or committed credentials.
- No production claim based solely on CI, a single VM or a successful archive restore.

## Current decision

**No paid infrastructure is authorized by this document.** The current objective is to make the code, deployment templates, migration procedures, test suites, backup/restore smoke tests and acceptance evidence reproducible. The funding packet will be assembled only after these free engineering gates are complete.


## Additional PostgreSQL 16 engineering evidence

The free-lab CI suite includes an isolated immediate-stop crash/restart drill and a disposable RLS/Worker least-privilege fixture. These improve reproducibility for process-crash recovery and database permission boundaries. They do not replace:
- power-loss or storage-device fault testing;
- production WAL archiving and point-in-time recovery witness;
- application-level cross-tenant forgery/replay tests against actual Paper event handlers;
- connection-pool tenant-context reset tests;
- independent Security, Risk and Database sign-off.
