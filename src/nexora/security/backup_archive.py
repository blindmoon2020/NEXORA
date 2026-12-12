"""Crash-safe publication primitives for PostgreSQL backup archives.

The caller supplies the pg_dump writer and an archive validator (for example,
pg_restore --list). Incomplete or invalid archives are never published at the
final destination. A hard process kill can leave a private temporary file;
orphan discovery is read-only so operators can review before cleanup.
"""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Callable


class BackupArchiveError(RuntimeError):
    """Raised when an archive cannot be safely produced or validated."""


def _fsync_directory(directory: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fd = os.open(directory, flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def create_backup_archive(
    destination: str | Path,
    *,
    writer: Callable[[Path], None],
    validator: Callable[[Path], None],
) -> dict[str, int | str]:
    """Write, validate, fsync and atomically publish an archive without clobbering.

    Writer and validator must raise on failure. Both receive only the private
    temporary path. The destination becomes visible only after validation.
    """
    dst = Path(destination)
    if not callable(writer) or not callable(validator):
        raise TypeError("writer and validator must be callable")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        raise FileExistsError(dst)
    fd, name = tempfile.mkstemp(
        prefix=f".{dst.name}.", suffix=".backup-tmp", dir=dst.parent
    )
    temp = Path(name)
    try:
        os.fchmod(fd, 0o600)
        os.close(fd)
        writer(temp)
        if not temp.is_file() or temp.stat().st_size <= 0:
            raise BackupArchiveError("backup writer produced no archive bytes")
        validator(temp)
        with temp.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(temp, dst)
        temp.unlink()
        _fsync_directory(dst.parent)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        temp.unlink(missing_ok=True)
        raise
    return {"path": str(dst), "bytes": dst.stat().st_size}


def find_orphaned_backup_archives(
    destination: str | Path, *, older_than_seconds: int, now_epoch: float | None = None
) -> list[Path]:
    """List old private temp candidates; never deletes files automatically."""
    import time

    dst = Path(destination)
    if isinstance(older_than_seconds, bool) or not isinstance(older_than_seconds, int) or older_than_seconds < 1:
        raise ValueError("older_than_seconds must be a positive integer")
    cutoff = (time.time() if now_epoch is None else now_epoch) - older_than_seconds
    if not dst.parent.exists():
        return []
    prefix = f".{dst.name}."
    candidates = []
    for path in dst.parent.iterdir():
        if not path.name.startswith(prefix) or not path.name.endswith(".backup-tmp"):
            continue
        try:
            stat = path.lstat()
        except FileNotFoundError:
            continue
        if path.is_symlink() or not path.is_file() or stat.st_mtime > cutoff:
            continue
        candidates.append(path)
    return sorted(candidates)
