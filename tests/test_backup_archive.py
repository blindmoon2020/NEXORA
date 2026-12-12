from __future__ import annotations

import multiprocessing
import os
from pathlib import Path
import time

import pytest

from nexora.security.backup_archive import (
    BackupArchiveError,
    create_backup_archive,
    find_orphaned_backup_archives,
)


def test_archive_is_published_only_after_writer_and_validator_succeed(tmp_path):
    destination = tmp_path / "daily.dump"
    result = create_backup_archive(
        destination,
        writer=lambda path: path.write_bytes(b"valid-archive"),
        validator=lambda path: (_ for _ in ()).throw(AssertionError("not called"))
        if path.stat().st_size == 0 else None,
    )
    assert destination.read_bytes() == b"valid-archive"
    assert result["bytes"] == len(b"valid-archive")
    assert list(tmp_path.glob(".*.backup-tmp")) == []


def test_validator_failure_never_publishes_and_cleans_temp(tmp_path):
    destination = tmp_path / "daily.dump"

    def reject(_path):
        raise BackupArchiveError("injected pg_restore --list validation failure")

    with pytest.raises(BackupArchiveError):
        create_backup_archive(
            destination, writer=lambda path: path.write_bytes(b"partial-or-invalid"),
            validator=reject,
        )
    assert not destination.exists()
    assert list(tmp_path.glob(".*.backup-tmp")) == []


def _crash_during_archive_write(destination, pipe):
    def writer(path):
        path.write_bytes(b"partial-pg-dump-output")
        pipe.send(str(path))
        pipe.recv()

    create_backup_archive(
        destination, writer=writer, validator=lambda _path: None
    )


def test_sigkill_during_archive_generation_never_publishes_final_archive(tmp_path):
    destination = tmp_path / "crash.dump"
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=True)
    process = context.Process(target=_crash_during_archive_write, args=(destination, child))
    process.start()
    child.close()
    temp_name = parent.recv()
    process.kill()
    process.join(timeout=15)
    parent.close()

    assert process.exitcode == -9
    assert not destination.exists()
    orphan = Path(temp_name)
    assert orphan.is_file()
    assert orphan.read_bytes() == b"partial-pg-dump-output"
    candidates = find_orphaned_backup_archives(
        destination, older_than_seconds=1, now_epoch=time.time() + 2
    )
    assert candidates == [orphan]
    # Discovery is intentionally read-only; cleanup requires an operator decision.
    assert orphan.exists()


def test_orphan_discovery_ignores_recent_and_symlink_candidates(tmp_path):
    destination = tmp_path / "daily.dump"
    recent = tmp_path / ".daily.dump.recent.backup-tmp"
    recent.write_bytes(b"active")
    old = tmp_path / ".daily.dump.old.backup-tmp"
    old.write_bytes(b"orphan")
    os.utime(old, (1, 1))
    link = tmp_path / ".daily.dump.link.backup-tmp"
    try:
        link.symlink_to(old)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this runner")

    assert find_orphaned_backup_archives(
        destination, older_than_seconds=60, now_epoch=1000
    ) == [old]
