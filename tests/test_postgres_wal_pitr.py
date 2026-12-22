from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
import socket
import subprocess
import time
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("NEXORA_ENABLE_WAL_PITR_DRILL") != "1",
    reason="dedicated PostgreSQL 16 WAL/PITR drill is enabled only in its CI job",
)


def _write_recovery_metrics(drill: str, metrics: dict[str, object]) -> None:
    """Append non-secret drill metrics to the CI artifact when configured."""
    destination = os.getenv("NEXORA_RECOVERY_METRICS_PATH")
    if not destination:
        return
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(records, list):
        raise AssertionError("recovery metrics artifact must contain a JSON list")
    records.append({"drill": drill, "metrics": metrics})
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(records, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _run(args: list[str], *, timeout: int = 60, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=timeout)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_ready(container: str, *, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = _run(["docker", "exec", container, "pg_isready", "-U", "postgres"], timeout=10, check=False)
        if result.returncode == 0:
            return
        time.sleep(0.5)
    logs = _run(["docker", "logs", container], timeout=15, check=False).stdout[-12000:]
    raise AssertionError(f"PostgreSQL container did not become ready: {logs}")


def _wait_host_ready(psycopg, port: int, password: str, *, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = "host port has not accepted a PostgreSQL connection"
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(
                host="127.0.0.1", port=port, dbname="postgres",
                user="postgres", password=password, connect_timeout=2,
            ) as conn:
                conn.execute("SELECT 1")
                return
        except psycopg.OperationalError as exc:
            last_error = str(exc)
            time.sleep(0.25)
    raise AssertionError(f"PostgreSQL container was ready internally but host connection failed: {last_error}")


def _wait_archived_count(container: str, previous_count: int, *, timeout: float = 45.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = _run([
            "docker", "exec", container, "psql", "-U", "postgres", "-d", "postgres",
            "-Atc", "SELECT archived_count FROM pg_stat_archiver",
        ], timeout=10, check=False)
        if result.returncode == 0 and result.stdout.strip().isdigit():
            count = int(result.stdout.strip())
            if count > previous_count:
                return count
        time.sleep(0.25)
    raise AssertionError("pg_stat_archiver did not confirm a new WAL segment after forced switch")


def test_postgres16_wal_point_in_time_recovery(tmp_path: Path) -> None:
    import psycopg

    suffix = uuid4().hex[:10]
    source = f"nexora-pitr-source-{suffix}"
    recovery = f"nexora-pitr-recovery-{suffix}"
    password = uuid4().hex
    archive_dir = tmp_path / "wal-archive"
    base_dir = tmp_path / "base-backup"
    archive_dir.mkdir()
    archive_dir.chmod(0o777)
    base_dir.mkdir()
    source_port = _free_port()
    recovery_port = _free_port()
    while recovery_port == source_port:
        recovery_port = _free_port()

    source_started = time.monotonic()
    try:
        _run([
            "docker", "run", "-d", "--name", source,
            "-e", f"POSTGRES_PASSWORD={password}",
            "-p", f"127.0.0.1:{source_port}:5432",
            "-v", f"{archive_dir}:/wal-archive",
            "postgres:16",
            "-c", "wal_level=replica",
            "-c", "archive_mode=on",
            "-c", "archive_timeout=1s",
            "-c", "archive_command=test ! -f /wal-archive/%f && cp %p /wal-archive/%f",
        ], timeout=90)
        _wait_ready(source)
        _wait_host_ready(psycopg, source_port, password)
        with psycopg.connect(
            host="127.0.0.1", port=source_port, dbname="postgres",
            user="postgres", password=password, connect_timeout=5,
        ) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
            assert version.startswith("16."), version
            assert conn.execute("SHOW archive_mode").fetchone()[0] == "on"
            assert conn.execute("SHOW wal_level").fetchone()[0] == "replica"
            conn.execute(
                "CREATE TABLE pitr_probe (marker text PRIMARY KEY, inserted_at timestamptz NOT NULL)"
            )
            conn.execute(
                "INSERT INTO pitr_probe VALUES (%s, clock_timestamp())", ("A",)
            )
            conn.commit()
        marker_a_acknowledged_at = datetime.now(timezone.utc)

        _run([
            "docker", "exec", "-e", f"PGPASSWORD={password}", source, "pg_basebackup",
            "-U", "postgres", "-D", "/tmp/nexora-base",
            "-Fp", "-X", "stream", "-c", "fast",
        ], timeout=180)
        _run(["docker", "exec", source, "pg_verifybackup", "/tmp/nexora-base"], timeout=120)
        backup_size_result = _run(["docker", "exec", source, "du", "-sb", "/tmp/nexora-base"], timeout=30)
        base_backup_bytes = int(backup_size_result.stdout.split()[0])
        assert base_backup_bytes > 0, "physical base backup unexpectedly contains zero bytes"
        _run(["docker", "cp", f"{source}:/tmp/nexora-base/.", str(base_dir)], timeout=60)

        with psycopg.connect(
            host="127.0.0.1", port=source_port, dbname="postgres",
            user="postgres", password=password, connect_timeout=5,
        ) as conn:
            archived_before = conn.execute(
                "SELECT archived_count FROM pg_stat_archiver"
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO pitr_probe VALUES (%s, clock_timestamp())", ("B",)
            )
            conn.commit()
        marker_b_acknowledged_at = datetime.now(timezone.utc)
        with psycopg.connect(
            host="127.0.0.1", port=source_port, dbname="postgres",
            user="postgres", password=password, connect_timeout=5,
        ) as conn:
            target_time = conn.execute("SELECT clock_timestamp()").fetchone()[0]
            conn.execute(
                "INSERT INTO pitr_probe VALUES (%s, clock_timestamp())", ("C",)
            )
            conn.commit()
            conn.execute("SELECT pg_switch_wal()")
            conn.commit()
        marker_c_acknowledged_at = datetime.now(timezone.utc)

        archived_after = _wait_archived_count(source, archived_before)
        _run(["docker", "kill", "--signal", "KILL", source], timeout=30)
        source_failure_at = datetime.now(timezone.utc)
        source_duration = time.monotonic() - source_started

        # Negative control: the same PITR target must not become available when
        # the required WAL archive is absent.
        negative_base = tmp_path / "negative-base"
        negative_archive = tmp_path / "negative-wal"
        negative_archive.mkdir()
        negative_base.mkdir()
        negative_container = f"nexora-pitr-negative-{suffix}"
        negative_time = target_time.strftime("%Y-%m-%d %H:%M:%S.%f%z")
        _run([
            "docker", "run", "--rm",
            "-v", f"{base_dir}:/source:ro",
            "-v", f"{negative_base}:/target",
            "alpine:3.20", "sh", "-ec",
            "cp -a /source/. /target/; "
            f"printf '%s\\n' \"restore_command = 'cp /wal-archive/%f %p'\" "
            f"\"recovery_target_time = '{negative_time}'\" "
            "\"recovery_target_inclusive = 'on'\" "
            "\"recovery_target_action = 'promote'\" >> /target/postgresql.auto.conf; "
            "touch /target/recovery.signal; chown -R 999:999 /target",
        ], timeout=90)
        try:
            _run([
                "docker", "run", "-d", "--name", negative_container,
                "-e", f"POSTGRES_PASSWORD={password}",
                "-p", f"127.0.0.1:{_free_port()}:5432",
                "-v", f"{negative_base}:/var/lib/postgresql/data",
                "-v", f"{negative_archive}:/wal-archive:ro",
                "postgres:16",
            ], timeout=90)
            negative_deadline = time.monotonic() + 20
            negative_container_running = None
            while time.monotonic() < negative_deadline:
                state = _run(
                    ["docker", "inspect", "--format", "{{.State.Running}}", negative_container],
                    timeout=5, check=False,
                )
                if state.returncode == 0 and state.stdout.strip().lower() == "false":
                    negative_container_running = False
                    break
                if state.returncode == 0 and state.stdout.strip().lower() == "true":
                    negative_container_running = True
                time.sleep(0.5)
            negative_logs = _run(
                ["docker", "logs", negative_container], timeout=15, check=False
            ).stdout + _run(
                ["docker", "logs", negative_container], timeout=15, check=False
            ).stderr
            # PostgreSQL can briefly accept read-only connections after reaching a
            # consistent state, then terminate when the requested target cannot be
            # reached without the missing WAL. The final container state is decisive.
            assert negative_container_running is False, (
                "PITR did not fail closed without its required WAL archive; "
                f"container_running={negative_container_running!r}; logs={negative_logs[-6000:]}"
            )
            assert (
                "restore" in negative_logs.lower()
                or "wal" in negative_logs.lower()
                or "recovery ended before configured recovery target" in negative_logs.lower()
            ), "negative recovery failed without an identifiable WAL/restore diagnostic"
        finally:
            _run(["docker", "rm", "-f", negative_container], timeout=30, check=False)

        data_dir = base_dir
        recovery_time = target_time.strftime("%Y-%m-%d %H:%M:%S.%f%z")
        recovery_started_at_utc = datetime.now(timezone.utc)
        recovery_started = time.monotonic()
        _run([
            "docker", "run", "--rm",
            "-v", f"{data_dir}:/mnt",
            "alpine:3.20", "sh", "-ec",
            f"printf '%s\\n' \"restore_command = 'cp /wal-archive/%f %p'\" \"recovery_target_time = '{recovery_time}'\" \"recovery_target_inclusive = 'on'\" \"recovery_target_action = 'promote'\" >> /mnt/postgresql.auto.conf; touch /mnt/recovery.signal; chown -R 999:999 /mnt",
        ], timeout=60)
        _run(["docker", "run", "-d", "--name", recovery,
              "-e", f"POSTGRES_PASSWORD={password}",
              "-p", f"127.0.0.1:{recovery_port}:5432",
              "-v", f"{data_dir}:/var/lib/postgresql/data",
              "-v", f"{archive_dir}:/wal-archive:ro",
              "postgres:16"], timeout=90)

        _wait_ready(recovery, timeout=90)
        deadline = time.monotonic() + 90
        markers: list[str] = []
        in_recovery = True
        recovered_version = ""
        while time.monotonic() < deadline:
            try:
                with psycopg.connect(
                    host="127.0.0.1", port=recovery_port, dbname="postgres",
                    user="postgres", password=password, connect_timeout=3,
                ) as conn:
                    in_recovery = conn.execute("SELECT pg_is_in_recovery()").fetchone()[0]
                    if not in_recovery:
                        marker_rows = conn.execute(
                            "SELECT marker FROM pitr_probe ORDER BY marker"
                        ).fetchall()
                        markers = [row[0] for row in marker_rows]
                        recovered_version = conn.execute("SHOW server_version").fetchone()[0]
                        break
            except psycopg.OperationalError:
                pass
            time.sleep(0.5)
        assert in_recovery is False, "recovery did not reach promotion before timeout"

        assert markers == ["A", "B"], f"expected recovery through B and before C, got {markers}"
        assert in_recovery is False, "recovery did not promote the restored instance"
        assert recovered_version.startswith("16."), recovered_version
        database_ready_at_utc = datetime.now(timezone.utc)
        recovery_duration = time.monotonic() - recovery_started
        latest_recovered_ack_at = marker_b_acknowledged_at if "B" in markers else marker_a_acknowledged_at
        pitr_data_loss_window_seconds = (
            source_failure_at - latest_recovered_ack_at
        ).total_seconds()
        assert pitr_data_loss_window_seconds >= 0

        metrics = {
            "server_version": recovered_version,
            "archive_mode": "on",
            "wal_level": "replica",
            "archived_wal_segments": archived_after,
            "base_backup_bytes": base_backup_bytes,
            "base_backup_manifest_verified": True,
            "source_setup_and_base_backup_seconds": round(source_duration, 6),
            "recovery_start_to_query_seconds": round(recovery_duration, 6),
            "incident_time_utc": source_failure_at.isoformat(),
            "latest_recovered_ack_utc": latest_recovered_ack_at.isoformat(),
            "latest_lost_ack_utc": marker_c_acknowledged_at.isoformat(),
            "lost_acknowledged_markers": ["C"],
            "pitr_data_loss_window_seconds": round(pitr_data_loss_window_seconds, 6),
            "rpo_measurement_scope": "synthetic CI point-in-time target; not production RPO",
            "recovery_started_at_utc": recovery_started_at_utc.isoformat(),
            "database_ready_at_utc": database_ready_at_utc.isoformat(),
            "rto_measurement_scope": "local base backup recovery setup to queryable PostgreSQL; excludes remote fetch and production KMS",
            "target_time_utc": target_time.isoformat(),
            "restored_markers": markers,
            "marker_c_excluded": True,
            "promoted": True,
            "scope": "ephemeral CI synthetic PostgreSQL 16; not a production RPO/RTO SLA",
        }
        print("NEXORA_WAL_PITR_METRICS=" + json.dumps(metrics, sort_keys=True))
        _write_recovery_metrics("physical_base_backup_wal_pitr", metrics)
    finally:
        _run(["docker", "rm", "-f", recovery], timeout=30, check=False)
        _run(["docker", "rm", "-f", source], timeout=30, check=False)
