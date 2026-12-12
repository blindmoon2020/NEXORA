from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("NEXORA_ENABLE_WAL_PITR_DRILL") != "1",
    reason="dedicated PostgreSQL 16 WAL/PITR drill is enabled only in its CI job",
)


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

        _run([
            "docker", "exec", "-e", f"PGPASSWORD={password}", source, "pg_basebackup",
            "-U", "postgres", "-D", "/tmp/nexora-base",
            "-Fp", "-X", "stream", "-c", "fast",
        ], timeout=180)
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

        archived_after = _wait_archived_count(source, archived_before)
        _run(["docker", "stop", source], timeout=60)
        source_duration = time.monotonic() - source_started

        data_dir = base_dir
        recovery_time = target_time.strftime("%Y-%m-%d %H:%M:%S.%f%z")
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

        recovery_started = time.monotonic()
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
                        markers = [row[0] for row in conn.execute(
                            "SELECT marker FROM pitr_probe ORDER BY marker"
                        ).fetchall()]
                        recovered_version = conn.execute("SHOW server_version").fetchone()[0]
                        break
            except psycopg.OperationalError:
                pass
            time.sleep(0.5)
        recovery_duration = time.monotonic() - recovery_started
        assert in_recovery is False, "recovery did not reach promotion before timeout"

        assert markers == ["A", "B"], f"expected recovery through B and before C, got {markers}"
        assert in_recovery is False, "recovery did not promote the restored instance"
        assert recovered_version.startswith("16."), recovered_version

        metrics = {
            "server_version": recovered_version,
            "archive_mode": "on",
            "wal_level": "replica",
            "archived_wal_segments": archived_after,
            "base_backup_bytes": sum(p.stat().st_size for p in data_dir.rglob("*") if p.is_file()),
            "source_setup_and_base_backup_seconds": round(source_duration, 6),
            "recovery_start_to_query_seconds": round(recovery_duration, 6),
            "target_time_utc": target_time.isoformat(),
            "restored_markers": markers,
            "marker_c_excluded": True,
            "promoted": True,
            "scope": "ephemeral CI synthetic PostgreSQL 16; not a production RPO/RTO SLA",
        }
        print("NEXORA_WAL_PITR_METRICS=" + json.dumps(metrics, sort_keys=True))
    finally:
        _run(["docker", "rm", "-f", recovery], timeout=30, check=False)
        _run(["docker", "rm", "-f", source], timeout=30, check=False)
