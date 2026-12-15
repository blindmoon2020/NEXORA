"""Post-restore structural, tenant-data and audit-chain verification.

A failed check is reported as unverified; callers must not promote or expose a
restored database when verified is false.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
import hashlib
import os
from pathlib import Path
import json
import re
from typing import Any, Mapping

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _audit_hash_v2(
    *,
    tenant_id: str,
    event_id: str,
    action: str,
    worker_id: str,
    lease_token: str,
    payload_sha256: str,
    evidence_sha256: str | None,
    actor_principal: str,
    recorded_at: Any,
    previous_hash: str,
) -> str:
    """Match the database's length-prefixed UTF-8 audit hash format."""
    timestamp = recorded_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    fields = (
        tenant_id, event_id, action, worker_id, lease_token.strip(),
        payload_sha256.strip(), (evidence_sha256 or "").strip(), actor_principal,
        timestamp, previous_hash.strip(),
    )
    material = "".join(
        f"{len(value.encode('utf-8'))}:{value}" for value in fields
    ).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _psycopg_sql() -> Any:
    """Load psycopg's SQL composer only when a PostgreSQL operation is invoked."""
    try:
        from psycopg import sql as psycopg_sql
    except ImportError as exc:
        raise RuntimeError("psycopg is required for PostgreSQL restore verification") from exc
    return psycopg_sql


def _identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} must be a safe lowercase PostgreSQL identifier")
    return value


def _ensure_authenticated_tenant_context(connection: Any, tenant_id: str) -> None:
    from nexora.security.tenant_context import current_tenant_id, establish_tenant_context

    active_tenant = current_tenant_id(connection)
    if active_tenant is not None:
        if active_tenant != tenant_id:
            raise RestoreVerificationError("restore verifier connection is bound to another tenant")
        return

    key_file = os.environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_FILE")
    key_hex = os.environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX", "")
    try:
        if key_file:
            key_hex = Path(key_file).read_text(encoding="ascii").strip()
        signing_key = bytes.fromhex(key_hex)
    except (OSError, UnicodeError, ValueError) as exc:
        raise RestoreVerificationError("authenticated tenant context signing key is unavailable") from exc
    key_id = os.environ.get("NEXORA_TENANT_CONTEXT_KEY_ID", "")
    subject_id = os.environ.get("NEXORA_TENANT_CONTEXT_SUBJECT_ID", "")
    if not key_id or not subject_id:
        raise RestoreVerificationError("restore verifier subject and signing key ID are required")
    try:
        establish_tenant_context(
            connection,
            tenant_id=tenant_id,
            subject_id=subject_id,
            # Match the tenant-scoped derivation used by the API, worker and outbox.
            signing_key=hashlib.sha256(signing_key + tenant_id.encode("utf-8")).digest(),
            key_id=key_id,
        )
    except (ValueError, PermissionError, RuntimeError) as exc:
        raise RestoreVerificationError("could not establish authenticated restore tenant context") from exc


def _digest(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def schema_fingerprint(connection: Any, *, schema: str = "nexora") -> str:
    """Hash PostgreSQL schema structure, security policy and executable objects.

    System catalogs are used so the result does not silently omit tables merely
    because the verifier role lacks SELECT on their business rows.
    """
    schema = _identifier(schema, "schema")
    # Deparser functions honor search_path; pin it transaction-locally so the
    # fingerprint is identical for admin and restricted runtime roles.
    connection.execute("SET LOCAL search_path TO pg_catalog, public")
    namespace = connection.execute(
        """SELECT nspname, pg_catalog.pg_get_userbyid(nspowner),
                  COALESCE(nspacl::text, '')
           FROM pg_catalog.pg_namespace WHERE nspname=%s""",
        (schema,),
    ).fetchall()
    relations = connection.execute(
        """SELECT c.relname, c.relkind, c.relpersistence,
                  c.relrowsecurity, c.relforcerowsecurity,
                  pg_catalog.pg_get_userbyid(c.relowner),
                  COALESCE(c.relacl::text, ''),
                  COALESCE(pg_catalog.pg_get_viewdef(c.oid, true), ''),
                  COALESCE(pg_catalog.pg_get_partkeydef(c.oid), '')
           FROM pg_catalog.pg_class AS c
           JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
           WHERE n.nspname=%s AND c.relkind IN ('r','p','v','m','f','S')
           ORDER BY c.relname""",
        (schema,),
    ).fetchall()
    columns = connection.execute(
        """SELECT c.relname, a.attnum, a.attname,
                  pg_catalog.format_type(a.atttypid, a.atttypmod),
                  a.attnotnull, a.attidentity, a.attgenerated,
                  COALESCE(pg_catalog.pg_get_expr(d.adbin, d.adrelid), ''),
                  COALESCE(a.attacl::text, '')
           FROM pg_catalog.pg_class AS c
           JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
           JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.oid
           LEFT JOIN pg_catalog.pg_attrdef AS d
             ON d.adrelid=a.attrelid AND d.adnum=a.attnum
           WHERE n.nspname=%s
             AND c.relkind IN ('r','p','v','m','f')
             AND a.attnum > 0 AND NOT a.attisdropped
           ORDER BY c.relname, a.attnum""",
        (schema,),
    ).fetchall()
    constraints = connection.execute(
        """SELECT c.relname, con.conname, con.contype, con.convalidated,
                  con.condeferrable, con.condeferred,
                  pg_catalog.pg_get_constraintdef(con.oid, true)
           FROM pg_catalog.pg_constraint AS con
           JOIN pg_catalog.pg_class AS c ON c.oid=con.conrelid
           JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
           WHERE n.nspname=%s
           ORDER BY c.relname, con.conname""",
        (schema,),
    ).fetchall()
    indexes = connection.execute(
        """SELECT tbl.relname, idx.relname, x.indisunique, x.indisprimary,
                  x.indisvalid, x.indisready, x.indislive,
                  pg_catalog.pg_get_indexdef(x.indexrelid)
           FROM pg_catalog.pg_index AS x
           JOIN pg_catalog.pg_class AS tbl ON tbl.oid=x.indrelid
           JOIN pg_catalog.pg_class AS idx ON idx.oid=x.indexrelid
           JOIN pg_catalog.pg_namespace AS n ON n.oid=tbl.relnamespace
           WHERE n.nspname=%s
           ORDER BY tbl.relname, idx.relname""",
        (schema,),
    ).fetchall()
    policies = connection.execute(
        """SELECT c.relname, p.polname, p.polcmd, p.polpermissive,
                  ARRAY(SELECT pg_catalog.pg_get_userbyid(role_oid)
                        FROM unnest(p.polroles) AS roles(role_oid)
                        ORDER BY 1)::text,
                  COALESCE(pg_catalog.pg_get_expr(p.polqual, p.polrelid), ''),
                  COALESCE(pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid), '')
           FROM pg_catalog.pg_policy AS p
           JOIN pg_catalog.pg_class AS c ON c.oid=p.polrelid
           JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
           WHERE n.nspname=%s
           ORDER BY c.relname, p.polname""",
        (schema,),
    ).fetchall()
    triggers = connection.execute(
        """SELECT c.relname, t.tgname, t.tgenabled,
                  pg_catalog.pg_get_triggerdef(t.oid, true)
           FROM pg_catalog.pg_trigger AS t
           JOIN pg_catalog.pg_class AS c ON c.oid=t.tgrelid
           JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
           WHERE n.nspname=%s AND NOT t.tgisinternal
           ORDER BY c.relname, t.tgname""",
        (schema,),
    ).fetchall()
    routines = connection.execute(
        """SELECT p.proname, p.prokind,
                  pg_catalog.pg_get_userbyid(p.proowner),
                  pg_catalog.pg_get_function_identity_arguments(p.oid),
                  pg_catalog.pg_get_function_result(p.oid),
                  p.provolatile, p.prosecdef,
                  COALESCE(p.proconfig::text, ''),
                  COALESCE(p.proacl::text, ''),
                  pg_catalog.pg_get_functiondef(p.oid)
           FROM pg_catalog.pg_proc AS p
           JOIN pg_catalog.pg_namespace AS n ON n.oid=p.pronamespace
           WHERE n.nspname=%s AND p.prokind IN ('f','p')
           ORDER BY p.proname, pg_catalog.pg_get_function_identity_arguments(p.oid)""",
        (schema,),
    ).fetchall()
    sequences = connection.execute(
        """SELECT c.relname, s.seqtypid::regtype::text, s.seqstart,
                  s.seqincrement, s.seqmax, s.seqmin, s.seqcache, s.seqcycle
           FROM pg_catalog.pg_sequence AS s
           JOIN pg_catalog.pg_class AS c ON c.oid=s.seqrelid
           JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
           WHERE n.nspname=%s ORDER BY c.relname""",
        (schema,),
    ).fetchall()
    extensions = connection.execute(
        """SELECT e.extname, e.extversion, n.nspname
           FROM pg_catalog.pg_extension AS e
           JOIN pg_catalog.pg_namespace AS n ON n.oid=e.extnamespace
           WHERE n.nspname=%s ORDER BY e.extname""",
        (schema,),
    ).fetchall()
    default_privileges = connection.execute(
        """SELECT pg_catalog.pg_get_userbyid(d.defaclrole), d.defaclobjtype,
                  COALESCE(d.defaclacl::text, '')
           FROM pg_catalog.pg_default_acl AS d
           WHERE d.defaclnamespace=(SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=%s)
           ORDER BY 1, 2""",
        (schema,),
    ).fetchall()

    material = {
        "namespace": [list(row) for row in namespace],
        "relations": [list(row) for row in relations],
        "columns": [list(row) for row in columns],
        "constraints": [list(row) for row in constraints],
        "indexes": [list(row) for row in indexes],
        "policies": [list(row) for row in policies],
        "triggers": [list(row) for row in triggers],
        "routines": [list(row) for row in routines],
        "sequences": [list(row) for row in sequences],
        "extensions": [list(row) for row in extensions],
        "default_privileges": [list(row) for row in default_privileges],
    }
    return hashlib.sha256(_canonical(material).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class TableDigestExpectation:
    row_count: int
    sha256: str

    def __post_init__(self) -> None:
        if isinstance(self.row_count, bool) or not isinstance(self.row_count, int) or self.row_count < 0:
            raise ValueError("table digest row_count must be a non-negative integer")
        _digest(self.sha256, "table digest sha256")


@dataclass(frozen=True, slots=True)
class TenantTableDigest:
    tenant_id: str
    schema: str
    table_name: str
    primary_key_columns: tuple[str, ...]
    row_count: int
    sha256: str


class RestoreVerificationError(RuntimeError):
    """Raised when a table cannot be safely reconciled."""


def tenant_table_digest(
    connection: Any,
    *,
    tenant_id: str,
    table: str,
    schema: str = "nexora",
    batch_size: int = 1000,
) -> TenantTableDigest:
    """Stream a deterministic SHA-256 digest of one tenant's rows ordered by PK."""
    psycopg_sql = _psycopg_sql()
    if not isinstance(tenant_id, str) or not tenant_id or tenant_id != tenant_id.strip():
        raise ValueError("tenant_id must be a normalized non-empty string")
    schema = _identifier(schema, "schema")
    table = _identifier(table, "table name")
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or not 1 <= batch_size <= 10000:
        raise ValueError("batch_size must be an integer between 1 and 10000")

    with connection.transaction():
        connection.execute(
            "SELECT set_config('nexora.tenant_id', %s, true)", (tenant_id,)
        )
        tenant_column = connection.execute(
            """SELECT 1
               FROM pg_catalog.pg_class AS c
               JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
               JOIN pg_catalog.pg_attribute AS a ON a.attrelid=c.oid
               WHERE n.nspname=%s AND c.relname=%s
                 AND a.attname='tenant_id' AND a.attnum > 0 AND NOT a.attisdropped""",
            (schema, table),
        ).fetchone()
        if tenant_column is None:
            raise RestoreVerificationError(f"{schema}.{table}: tenant_id column or table is missing")

        pk_rows = connection.execute(
            """SELECT a.attname
               FROM pg_catalog.pg_index AS i
               JOIN pg_catalog.pg_class AS c ON c.oid=i.indrelid
               JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
               CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS key(attnum, ord)
               JOIN pg_catalog.pg_attribute AS a
                 ON a.attrelid=c.oid AND a.attnum=key.attnum
               WHERE n.nspname=%s AND c.relname=%s AND i.indisprimary
               ORDER BY key.ord""",
            (schema, table),
        ).fetchall()
        primary_key = tuple(row[0] for row in pk_rows)
        if not primary_key:
            raise RestoreVerificationError(f"{schema}.{table}: primary key is required for stable row hashing")

        digest = hashlib.sha256()
        header = _canonical({
            "tenant_id": tenant_id,
            "schema": schema,
            "table": table,
            "primary_key_columns": primary_key,
        }).encode("utf-8")
        digest.update(len(header).to_bytes(8, "big"))
        digest.update(header)

        order_by = psycopg_sql.SQL(", ").join(psycopg_sql.Identifier(column) for column in primary_key)
        query = psycopg_sql.SQL(
            "SELECT row_to_json(row_data)::text FROM {}.{} AS row_data "
            "WHERE tenant_id = %s ORDER BY {}"
        ).format(psycopg_sql.Identifier(schema), psycopg_sql.Identifier(table), order_by)
        row_count = 0
        with connection.cursor(name="nexora_restore_row_digest") as cursor:
            cursor.execute(query, (tenant_id,))
            while True:
                batch = cursor.fetchmany(batch_size)
                if not batch:
                    break
                for (row_json,) in batch:
                    payload = row_json.encode("utf-8")
                    digest.update(len(payload).to_bytes(8, "big"))
                    digest.update(payload)
                    row_count += 1

    return TenantTableDigest(
        tenant_id=tenant_id,
        schema=schema,
        table_name=table,
        primary_key_columns=primary_key,
        row_count=row_count,
        sha256=digest.hexdigest(),
    )


@dataclass(frozen=True, slots=True)
class SequenceState:
    schema: str
    sequence_name: str
    last_value: int
    is_called: bool
    start_value: int
    increment_by: int
    max_value: int
    min_value: int
    cache_size: int
    cycle: bool

    def __post_init__(self) -> None:
        _identifier(self.schema, "sequence schema")
        _identifier(self.sequence_name, "sequence name")
        for field in ("last_value", "start_value", "increment_by", "max_value",
                      "min_value", "cache_size"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{field} must be an integer")
        if not isinstance(self.is_called, bool) or not isinstance(self.cycle, bool):
            raise ValueError("is_called and cycle must be booleans")
        if self.increment_by == 0 or self.cache_size < 1:
            raise ValueError("sequence increment must be non-zero and cache_size positive")


@dataclass(frozen=True, slots=True)
class SequenceVerificationReport:
    verified: bool
    actual_states: tuple[SequenceState, ...]
    issues: tuple[str, ...]


def capture_sequence_states(
    connection: Any, *, schema: str = "nexora"
) -> tuple[SequenceState, ...]:
    """Capture sequence configuration and live last_value/is_called state."""
    psycopg_sql = _psycopg_sql()
    schema = _identifier(schema, "schema")
    with connection.transaction():
        names = connection.execute(
            """SELECT c.relname
               FROM pg_catalog.pg_class AS c
               JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
               WHERE n.nspname=%s AND c.relkind='S'
               ORDER BY c.relname""",
            (schema,),
        ).fetchall()
        states = []
        for (name,) in names:
            config = connection.execute(
                """SELECT s.seqstart, s.seqincrement, s.seqmax, s.seqmin,
                          s.seqcache, s.seqcycle
                   FROM pg_catalog.pg_sequence AS s
                   JOIN pg_catalog.pg_class AS c ON c.oid=s.seqrelid
                   JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
                   WHERE n.nspname=%s AND c.relname=%s""",
                (schema, name),
            ).fetchone()
            if config is None:
                raise RestoreVerificationError(f"{schema}.{name}: sequence configuration is missing")
            live = connection.execute(
                psycopg_sql.SQL("SELECT last_value, is_called FROM {}.{}").format(
                    psycopg_sql.Identifier(schema), psycopg_sql.Identifier(name)
                )
            ).fetchone()
            states.append(SequenceState(
                schema=schema,
                sequence_name=name,
                last_value=int(live[0]),
                is_called=bool(live[1]),
                start_value=int(config[0]),
                increment_by=int(config[1]),
                max_value=int(config[2]),
                min_value=int(config[3]),
                cache_size=int(config[4]),
                cycle=bool(config[5]),
            ))
    return tuple(states)


def verify_sequence_states(
    connection: Any,
    *,
    expected_states: tuple[SequenceState, ...] | list[SequenceState],
    schema: str = "nexora",
) -> SequenceVerificationReport:
    """Compare restored sequence configuration and live state with authenticated evidence."""
    schema = _identifier(schema, "schema")
    if not isinstance(expected_states, (tuple, list)):
        raise TypeError("expected_states must be a tuple or list of SequenceState")
    expected_by_name: dict[str, SequenceState] = {}
    for state in expected_states:
        if not isinstance(state, SequenceState):
            raise TypeError("expected_states entries must be SequenceState")
        if state.schema != schema:
            raise ValueError("expected sequence state belongs to a different schema")
        if state.sequence_name in expected_by_name:
            raise ValueError(f"duplicate expected sequence: {state.sequence_name}")
        expected_by_name[state.sequence_name] = state

    actual_states = capture_sequence_states(connection, schema=schema)
    actual_by_name = {state.sequence_name: state for state in actual_states}
    issues: list[str] = []
    for name in sorted(set(expected_by_name) - set(actual_by_name)):
        issues.append(f"{schema}.{name}: expected sequence is missing")
    for name in sorted(set(actual_by_name) - set(expected_by_name)):
        issues.append(f"{schema}.{name}: unexpected sequence exists")
    for name in sorted(set(expected_by_name) & set(actual_by_name)):
        if expected_by_name[name] != actual_by_name[name]:
            issues.append(f"{schema}.{name}: restored sequence state or configuration mismatch")
    return SequenceVerificationReport(
        verified=not issues,
        actual_states=actual_states,
        issues=tuple(issues),
    )



@dataclass(frozen=True, slots=True)
class RuntimeSecurityReport:
    role_name: str
    role_flags: tuple[tuple[str, bool], ...]
    protected_tables: tuple[str, ...]
    verified: bool
    issues: tuple[str, ...]


def verify_runtime_role_security(
    connection: Any,
    *,
    role_name: str = "nexora_runtime",
    schema: str = "nexora",
    tenant_tables: tuple[str, ...] | list[str],
) -> RuntimeSecurityReport:
    """Verify a least-privilege NOLOGIN role and forced RLS on tenant tables."""
    role_name = _identifier(role_name, "role_name")
    schema = _identifier(schema, "schema")
    if not isinstance(tenant_tables, (tuple, list)):
        raise TypeError("tenant_tables must be a tuple or list")
    tables = tuple(_identifier(table, "tenant table") for table in tenant_tables)
    if len(set(tables)) != len(tables):
        raise ValueError("tenant_tables must not contain duplicates")

    issues: list[str] = []
    role = connection.execute(
        """SELECT oid, rolsuper, rolbypassrls, rolcanlogin, rolinherit,
                  rolcreaterole, rolcreatedb, rolreplication
           FROM pg_catalog.pg_roles WHERE rolname=%s""",
        (role_name,),
    ).fetchone()
    flags: tuple[tuple[str, bool], ...] = ()
    protected: list[str] = []
    if role is None:
        issues.append(f"runtime role {role_name} is missing")
    else:
        role_oid, superuser, bypass_rls, can_login, inherit, create_role, create_db, replication = role
        flags = (
            ("superuser", bool(superuser)),
            ("bypassrls", bool(bypass_rls)),
            ("can_login", bool(can_login)),
            ("inherit", bool(inherit)),
            ("create_role", bool(create_role)),
            ("create_db", bool(create_db)),
            ("replication", bool(replication)),
        )
        for name, enabled in flags:
            if enabled:
                issues.append(f"runtime role has forbidden attribute: {name}")
        memberships = connection.execute(
            """SELECT parent.rolname
               FROM pg_catalog.pg_auth_members AS membership
               JOIN pg_catalog.pg_roles AS parent ON parent.oid=membership.roleid
               WHERE membership.member=%s ORDER BY parent.rolname""",
            (role_oid,),
        ).fetchall()
        if memberships:
            issues.append(
                "runtime role has unexpected role memberships: "
                + ", ".join(row[0] for row in memberships)
            )

        for table in tables:
            state = connection.execute(
                """SELECT c.relrowsecurity, c.relforcerowsecurity,
                          EXISTS (
                              SELECT 1 FROM pg_catalog.pg_policy AS p
                              WHERE p.polrelid=c.oid
                          ),
                          pg_catalog.has_table_privilege(%s, c.oid, 'SELECT')
                   FROM pg_catalog.pg_class AS c
                   JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
                   WHERE n.nspname=%s AND c.relname=%s""",
                (role_oid, schema, table),
            ).fetchone()
            if state is None:
                issues.append(f"{schema}.{table}: tenant table is missing")
                continue
            rls_enabled, rls_forced, has_policy, can_select = (bool(value) for value in state)
            if not rls_enabled:
                issues.append(f"{schema}.{table}: row-level security is disabled")
            if not rls_forced:
                issues.append(f"{schema}.{table}: row-level security is not forced")
            if not has_policy:
                issues.append(f"{schema}.{table}: no row-level security policy exists")
            if not can_select:
                issues.append(f"{schema}.{table}: runtime role lacks SELECT privilege")
            if rls_enabled and rls_forced and has_policy and can_select:
                protected.append(table)

    return RuntimeSecurityReport(
        role_name=role_name,
        role_flags=flags,
        protected_tables=tuple(protected),
        verified=not issues,
        issues=tuple(issues),
    )


@dataclass(frozen=True, slots=True)
class RestoreVerificationReport:
    tenant_id: str
    schema: str
    schema_sha256: str
    table_row_counts: dict[str, int]
    table_sha256: dict[str, str]
    sequence_states: tuple[SequenceState, ...]
    runtime_role_verified: bool | None
    audit_entries: int
    audit_head_sha256: str
    verified: bool
    issues: tuple[str, ...]


def verify_restored_database(
    connection: Any,
    *,
    tenant_id: str,
    expected_table_counts: Mapping[str, int],
    schema: str = "nexora",
    expected_schema_sha256: str | None = None,
    expected_audit_head_sha256: str | None = None,
    expected_table_digests: Mapping[str, TableDigestExpectation] | None = None,
    expected_sequence_states: tuple[SequenceState, ...] | list[SequenceState] | None = None,
    expected_tenant_tables: tuple[str, ...] | list[str] | None = None,
    runtime_role_name: str = "nexora_runtime",
) -> RestoreVerificationReport:
    """Reconcile tenant row counts, schema fingerprint and outbox audit hash chain.

    Expected counts and optional hashes must come from authenticated backup
    evidence. Table names are strictly validated and every table must expose a
    tenant_id column before it is queried.
    """
    psycopg_sql = _psycopg_sql()
    if not isinstance(tenant_id, str) or not tenant_id or tenant_id != tenant_id.strip():
        raise ValueError("tenant_id must be a normalized non-empty string")
    schema = _identifier(schema, "schema")
    if not isinstance(expected_table_counts, Mapping):
        raise TypeError("expected_table_counts must be a mapping")
    if expected_schema_sha256 is not None:
        _digest(expected_schema_sha256, "expected_schema_sha256")
    runtime_role_name = _identifier(runtime_role_name, "runtime_role_name")
    if expected_tenant_tables is not None:
        if not isinstance(expected_tenant_tables, (tuple, list)):
            raise TypeError("expected_tenant_tables must be a tuple or list")
        tenant_table_names = tuple(
            _identifier(table, "tenant table") for table in expected_tenant_tables
        )
        if len(set(tenant_table_names)) != len(tenant_table_names):
            raise ValueError("expected_tenant_tables must not contain duplicates")
    else:
        tenant_table_names = None
    if expected_audit_head_sha256 is not None:
        _digest(expected_audit_head_sha256, "expected_audit_head_sha256")

    expected: dict[str, int] = {}
    for table, count in expected_table_counts.items():
        table = _identifier(table, "table name")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"expected row count for {table} must be a non-negative integer")
        expected[table] = count

    if expected_table_digests is None:
        expected_table_digests = {}
    if not isinstance(expected_table_digests, Mapping):
        raise TypeError("expected_table_digests must be a mapping")
    digest_expectations: dict[str, TableDigestExpectation] = {}
    for table, expectation in expected_table_digests.items():
        table = _identifier(table, "table name")
        if not isinstance(expectation, TableDigestExpectation):
            raise TypeError(f"expected digest for {table} must be TableDigestExpectation")
        digest_expectations[table] = expectation

    issues: list[str] = []
    actual: dict[str, int] = {}
    actual_digests: dict[str, str] = {}
    audit_entries = 0
    audit_head = "0" * 64
    actual_sequence_states: tuple[SequenceState, ...] = ()
    runtime_role_verified: bool | None = None

    with connection.transaction():
        _ensure_authenticated_tenant_context(connection, tenant_id)
        schema_hash = schema_fingerprint(connection, schema=schema)
        if expected_schema_sha256 is not None and schema_hash != expected_schema_sha256:
            issues.append("schema fingerprint mismatch")

        for table in sorted(set(expected) | set(digest_expectations)):
            if table in digest_expectations:
                try:
                    actual_digest = tenant_table_digest(
                        connection, tenant_id=tenant_id, table=table, schema=schema
                    )
                except RestoreVerificationError as exc:
                    issues.append(str(exc))
                    continue
                actual[table] = actual_digest.row_count
                actual_digests[table] = actual_digest.sha256
                expected_digest = digest_expectations[table]
                if actual_digest.row_count != expected_digest.row_count:
                    issues.append(
                        f"{table}: digest evidence expected {expected_digest.row_count} rows, "
                        f"found {actual_digest.row_count}"
                    )
                if actual_digest.sha256 != expected_digest.sha256:
                    issues.append(f"{table}: tenant row digest mismatch")
                if table in expected and actual_digest.row_count != expected[table]:
                    issues.append(
                        f"{table}: expected {expected[table]} rows for tenant, "
                        f"found {actual_digest.row_count}"
                    )
                continue

            has_tenant = connection.execute(
                """SELECT 1 FROM information_schema.columns
                   WHERE table_schema=%s AND table_name=%s AND column_name='tenant_id'""",
                (schema, table),
            ).fetchone()
            if has_tenant is None:
                issues.append(f"{table}: missing tenant_id column or table")
                continue
            query = psycopg_sql.SQL("SELECT count(*) FROM {}.{} WHERE tenant_id = %s").format(
                psycopg_sql.Identifier(schema), psycopg_sql.Identifier(table)
            )
            actual_count = int(connection.execute(query, (tenant_id,)).fetchone()[0])
            actual[table] = actual_count
            if actual_count != expected[table]:
                issues.append(
                    f"{table}: expected {expected[table]} rows for tenant, found {actual_count}"
                )

        audit_table = connection.execute(
            """SELECT 1 FROM information_schema.tables
               WHERE table_schema='nexora' AND table_name='outbox_audit'"""
        ).fetchone()
        if audit_table is None:
            issues.append("nexora.outbox_audit table is missing")
        else:
            rows = connection.execute(
                """SELECT event_id, action, worker_id, lease_token, payload_sha256,
                          evidence_sha256, previous_hash, entry_hash, recorded_at,
                          hash_version, actor_principal
                   FROM nexora.outbox_audit
                   WHERE tenant_id=%s ORDER BY audit_id""",
                (tenant_id,),
            ).fetchall()
            previous = "0" * 64
            for index, row in enumerate(rows, start=1):
                (
                    event_id, action, worker_id, lease_token, payload_sha256,
                    evidence_sha256, stored_previous, entry_hash, recorded_at,
                    hash_version, actor_principal,
                ) = row
                stored_previous = str(stored_previous).strip()
                entry_hash = str(entry_hash).strip()
                if stored_previous != previous:
                    issues.append(f"audit entry {index}: previous hash does not link to prior entry")
                if hash_version == 1:
                    material = {
                        "tenant_id": tenant_id,
                        "event_id": str(event_id),
                        "action": action,
                        "worker_id": str(worker_id),
                        "lease_token": str(lease_token),
                        "payload_sha256": str(payload_sha256).strip(),
                        "recorded_at": recorded_at.astimezone(timezone.utc).isoformat(),
                        "previous_hash": stored_previous,
                    }
                    if evidence_sha256 is not None:
                        material["evidence_sha256"] = str(evidence_sha256).strip()
                    calculated = hashlib.sha256(_canonical(material).encode("utf-8")).hexdigest()
                elif hash_version == 2:
                    calculated = _audit_hash_v2(
                        tenant_id=tenant_id,
                        event_id=str(event_id),
                        action=action,
                        worker_id=str(worker_id),
                        lease_token=str(lease_token),
                        payload_sha256=str(payload_sha256),
                        evidence_sha256=None if evidence_sha256 is None else str(evidence_sha256),
                        actor_principal=str(actor_principal),
                        recorded_at=recorded_at,
                        previous_hash=stored_previous,
                    )
                else:
                    issues.append(f"audit entry {index}: unsupported hash version {hash_version}")
                    calculated = ""
                if calculated != entry_hash:
                    issues.append(f"audit entry {index}: entry hash mismatch")
                previous = entry_hash
            audit_entries = len(rows)
            audit_head = previous

        if expected_audit_head_sha256 is not None and audit_head != expected_audit_head_sha256:
            issues.append("audit chain head does not match authenticated backup evidence")

        if expected_sequence_states is not None:
            sequence_report = verify_sequence_states(
                connection, expected_states=expected_sequence_states, schema=schema
            )
            actual_sequence_states = sequence_report.actual_states
            issues.extend(sequence_report.issues)

        if tenant_table_names is not None:
            runtime_report = verify_runtime_role_security(
                connection, role_name=runtime_role_name,
                schema=schema, tenant_tables=tenant_table_names,
            )
            runtime_role_verified = runtime_report.verified
            issues.extend(runtime_report.issues)

    return RestoreVerificationReport(
        tenant_id=tenant_id,
        schema=schema,
        schema_sha256=schema_hash,
        table_row_counts=actual,
        table_sha256=actual_digests,
        sequence_states=actual_sequence_states,
        runtime_role_verified=runtime_role_verified,
        audit_entries=audit_entries,
        audit_head_sha256=audit_head,
        verified=not issues,
        issues=tuple(issues),
    )
