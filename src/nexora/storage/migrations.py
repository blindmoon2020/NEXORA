"""Checksum-verified PostgreSQL migration runner.

Run with a dedicated schema-owner connection, never an application runtime role.
Existing manually-managed schemas are rejected unless their migration history is
explicitly baselined by a separate reviewed procedure.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
from typing import Protocol


class MigrationConnection(Protocol):
    def execute(self, query: str, params: tuple[object, ...] = ()): ...
    def transaction(self): ...


class MigrationError(RuntimeError):
    """Migration history or execution could not be trusted."""


class MigrationDriftError(MigrationError):
    """An applied migration differs from the checked-in migration artifact."""


class UntrackedSchemaError(MigrationError):
    """Application schema exists without an auditable migration ledger."""


@dataclass(frozen=True, slots=True)
class Migration:
    version: str
    filename: str
    checksum: str
    sql: str


@dataclass(frozen=True, slots=True)
class MigrationReport:
    applied_versions: tuple[str, ...]
    already_applied_versions: tuple[str, ...]


_VERSIONED_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
_LOCK_KEY = 0x4E45584F5241  # Stable NEXORA-specific PostgreSQL advisory lock key.


def _load_migrations(directory: str | Path) -> tuple[Migration, ...]:
    root = Path(directory)
    if not root.is_dir():
        raise MigrationError("migration directory does not exist")
    migrations: list[Migration] = []
    for path in sorted(root.glob("*.sql")):
        match = _VERSIONED_NAME.fullmatch(path.name)
        if not match:
            raise MigrationError(f"invalid migration filename: {path.name}")
        sql_text = path.read_text(encoding="utf-8")
        if not sql_text.strip():
            raise MigrationError(f"empty migration: {path.name}")
        migrations.append(Migration(
            match.group(1), path.name,
            hashlib.sha256(sql_text.encode("utf-8")).hexdigest(),
            sql_text,
        ))
    if not migrations:
        raise MigrationError("no versioned SQL migrations found")
    versions = [item.version for item in migrations]
    expected = [f"{number:04d}" for number in range(1, len(versions) + 1)]
    if versions != expected:
        raise MigrationError(f"migration versions must be unique and contiguous from 0001; found {[(item.version, item.filename) for item in migrations]}")
    return tuple(migrations)


def apply_migrations(
    connection: MigrationConnection,
    directory: str | Path,
) -> MigrationReport:
    """Apply ordered migrations exactly once, with checksums and a session lock.

    The caller supplies a dedicated DDL/schema-owner connection. The runner
    refuses to adopt a pre-existing schema with no migration ledger.
    """
    if not callable(getattr(connection, "execute", None)) or not callable(
        getattr(connection, "transaction", None)
    ):
        raise TypeError("connection must support execute() and transaction()")
    if getattr(connection, "autocommit", None) is not True:
        raise ValueError("migration connection must use autocommit=True for isolated migration transactions")
    migrations = _load_migrations(directory)
    by_version = {item.version: item for item in migrations}

    with connection.transaction():
        connection.execute("CREATE SCHEMA IF NOT EXISTS nexora")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS nexora.schema_migrations (
                   version text PRIMARY KEY CHECK (version ~ '^[0-9]{4}$'),
                   filename text NOT NULL UNIQUE,
                   checksum_sha256 text NOT NULL
                       CHECK (checksum_sha256 ~ '^[0-9a-f]{64}$'),
                   applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
               )"""
        )

    # Session-level lock serializes independent migration processes, while
    # each individual migration remains its own atomic transaction.
    with connection.transaction():
        connection.execute("SELECT pg_advisory_lock(%s)", (_LOCK_KEY,))

    try:
        with connection.transaction():
            rows = connection.execute(
                """SELECT version, filename, checksum_sha256
                   FROM nexora.schema_migrations ORDER BY version"""
            ).fetchall()
        applied = {str(version): (str(filename), str(checksum))
                   for version, filename, checksum in rows}

        if not applied:
            with connection.transaction():
                existing = connection.execute(
                    """SELECT count(*) FROM pg_class c
                       JOIN pg_namespace n ON n.oid=c.relnamespace
                       WHERE n.nspname='nexora' AND c.relkind IN ('r','p','v','m')
                         AND c.relname <> 'schema_migrations'"""
                ).fetchone()[0]
            if existing:
                raise UntrackedSchemaError(
                    "existing NEXORA objects have no migration ledger; "
                    "review and baseline the schema explicitly before applying migrations"
                )
        else:
            unknown = sorted(set(applied) - set(by_version))
            if unknown:
                raise MigrationDriftError(
                    "database contains migrations absent from this release: " + ",".join(unknown)
                )
            ordered_applied = sorted(applied)
            expected_applied = [f"{number:04d}" for number in range(1, len(ordered_applied) + 1)]
            if ordered_applied != expected_applied:
                raise MigrationDriftError("database migration history contains a version gap")
            for version, (filename, checksum) in applied.items():
                current = by_version[version]
                if filename != current.filename or checksum != current.checksum:
                    raise MigrationDriftError(
                        f"applied migration {version} differs from its checked-in filename or checksum"
                    )

        newly_applied: list[str] = []
        already_applied = tuple(sorted(applied))
        for migration in migrations:
            if migration.version in applied:
                continue
            with connection.transaction():
                connection.execute(migration.sql)
                connection.execute(
                    """INSERT INTO nexora.schema_migrations
                       (version, filename, checksum_sha256)
                       VALUES (%s, %s, %s)""",
                    (migration.version, migration.filename, migration.checksum),
                )
            newly_applied.append(migration.version)

        return MigrationReport(tuple(newly_applied), already_applied)
    finally:
        with connection.transaction():
            connection.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_KEY,))
