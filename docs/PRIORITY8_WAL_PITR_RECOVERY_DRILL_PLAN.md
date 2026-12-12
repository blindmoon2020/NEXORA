# Priority 8 — PostgreSQL 16 WAL/PITR Recovery Drill Plan

**Status:** implementation plan on branch test/postgres-wal-pitr-recovery-drill
**Scope:** ephemeral GitHub Actions CI only; synthetic data; zero paid infrastructure
**Safety:** paper-only. This plan does not authorize production backup, customer data storage, or live execution.

## 1. Objective

Extend the merged PR #163 custom-archive backup/restore test with a separate PostgreSQL 16 Write-Ahead Log (WAL) archiving and Point-in-Time Recovery (PITR) drill. The test must prove recovery to a selected committed point and exclusion of a later committed marker.

## 2. Required topology

- Start a dedicated, disposable PostgreSQL 16 container for this drill; do not modify the existing shared PostgreSQL integration service configuration in-place until the test is independently validated.
- Configure the disposable server at startup with WAL archiving enabled and an archive command writing to a dedicated temporary archive directory.
- Use a separate base-backup directory and a separate recovery target data directory.
- Keep the archive, base backup, and restored data directory isolated from the repository workspace and delete them on all exit paths.
- Use only deterministic synthetic rows and generated identifiers.

## 3. Test sequence

1. Start PostgreSQL 16 with wal_level=replica, archive_mode=on, and a bounded archive_command; verify SHOW server_version, SHOW archive_mode, and SHOW wal_level.
2. Create a probe table and commit marker A.
3. Take a consistent physical base backup with PostgreSQL 16 pg_basebackup; record start/end monotonic timings and backup manifest verification.
4. Commit marker B after the base backup; force a WAL switch and wait with a bounded timeout until the required WAL segment is archived.
5. Record a recovery target timestamp after marker B, then commit marker C; force another WAL switch and wait for archive completion.
6. Stop the source cleanly and restore the base backup into an isolated recovery directory.
7. Configure restore_command, recovery.signal, recovery_target_time, and recovery_target_action=promote using a deterministic timestamp boundary that includes B and excludes C.
8. Start the restored instance on a separate port/socket; verify it reaches recovery completion and becomes queryable.
9. Assert A and B exist, C does not; verify database identity and row counts.
10. Emit structured JSON metrics with server version, base-backup bytes, WAL bytes/segments, backup duration, recovery duration, target timestamp, restored markers, archive verification, and explicit scope=ephemeral CI synthetic database; not a production SLA.
11. Always stop both instances and remove temporary data, including on assertion failure or timeout.

## 4. Correctness and safety requirements

- Never use wall-clock sleeps as the only archive-completion signal; poll pg_stat_archiver and/or verify the expected WAL segment exists, with a strict timeout.
- Do not use shell interpolation for untrusted input. Generate identifiers locally and pass SQL parameters through psycopg.
- Do not put credentials in process arguments or logs. Use ephemeral CI-only credentials and environment variables.
- Pin PostgreSQL server and client tools to major version 16; assert actual versions rather than relying only on image tags.
- Bound every subprocess and polling loop; collect diagnostics on failure without leaking secrets.
- Verify base-backup manifest/checksums and WAL segment continuity before accepting recovery.
- Do not call measured CI durations production RPO/RTO. The result is a reproducible recovery-point correctness drill, not an SLA.
- Keep the existing PR #163 custom-archive test intact; PITR is an additional independent test.

## 5. Acceptance criteria

- [ ] Dedicated PostgreSQL 16.16-or-compatible-16 source and recovery instances start successfully.
- [ ] WAL archiving is enabled and archive command failures are observable.
- [ ] Base backup manifest verification succeeds.
- [ ] Required WAL segments are archived and validated.
- [ ] Recovery reaches the chosen timestamp and promotes successfully.
- [ ] Marker A and marker B are present; marker C is absent.
- [ ] Negative test proves recovery fails closed when a required WAL segment is missing or corrupted.
- [ ] Cleanup runs after success, assertion failure, timeout, and subprocess failure.
- [ ] Structured metrics are emitted and explicitly scoped to ephemeral synthetic CI.
- [ ] All required PR workflows pass on the exact head; post-merge workflows pass on the merge commit.
- [ ] Documentation and Issue #155 evidence are updated without closing external acceptance gates.

## 6. Explicitly out of scope

This CI drill does not prove encrypted off-site backup, immutable object storage, KMS/HSM key custody, provider durability, production-scale throughput, cross-region recovery, independent restore witnessing, deployed Staging, customer-data recovery, or contractual RPO/RTO. Those remain external Priority 8 acceptance gates in Issue #155.

## 7. Pre-implementation review findings from PR #163

- The merged custom-format test uses PostgreSQL 16.16 tools in the ephemeral service container.
- It restores to a separate database and proves the post-backup committed marker is excluded.
- It records SHA-256, backup/restore duration and a clearly labeled simulated RPO window.
- The PR #163 test is a logical pg_dump/pg_restore drill; it is not WAL/PITR. The PITR test must therefore remain a separate test and evidence item.