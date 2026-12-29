# PostgreSQL 16 free-lab acceptance evidence

This directory contains disposable, synthetic-data-only acceptance drills. These scripts do not provision a persistent host and do not certify production readiness.

## PostgreSQL crash recovery

Install PostgreSQL 16 server/client binaries, then run:

```bash
bash ops/free-lab/crash_recovery_lab.sh
```

The script initializes an isolated temporary PostgreSQL 16 cluster with `fsync`, `full_page_writes`, and `synchronous_commit` enabled, commits a fixture row, stops the server using PostgreSQL's `pg_ctl -m immediate` crash-stop mode, restarts it, verifies the committed row, and verifies a subsequent write. It removes the temporary cluster on exit.

This is a process-crash/restart recovery drill. It is not a simulated power loss, disk corruption, WAL archive/PITR proof, or a production RPO/RTO certification.

## Tenant isolation and Worker least privilege

Run against an empty disposable PostgreSQL 16 database with an administrative connection:

```bash
bash ops/free-lab/tenant_worker_acceptance.sh
```

The test creates separate owner and worker roles, enables and forces Row-Level Security (RLS), and checks:
- tenant A cannot read tenant B rows;
- tenant A cannot insert a row for tenant B;
- the Worker role cannot create tables;
- the Worker role has no database CREATE, table UPDATE, DELETE, or TRUNCATE privileges.

The fixture uses `SET ROLE` to test database grants and RLS. It does not replace tests of NEXORA's application-level tenant context binding, connection-pool reset behavior, privileged-role bypass resistance, or real worker event handlers.

## Evidence boundary

A green CI run demonstrates that the committed test commands completed in the declared GitHub-hosted environment. It does not establish a persistent Staging host, independent Security/Database sign-off, encrypted offsite backups, hardware-failure tolerance, or production service-level objectives.
