"""Post-restore structural, tenant-data and audit-chain verification.

A failed check is reported as unverified; callers must not promote or expose a
restored database when verified is false.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any, Mapping

from psycopg import sql

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{field} must be a safe lowercase PostgreSQL identifier")
    return value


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
class RestoreVerificationReport:
    tenant_id: str
    schema: str
    schema_sha256: str
    table_row_counts: dict[str, int]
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
) -> RestoreVerificationReport:
    """Reconcile tenant row counts, schema fingerprint and outbox audit hash chain.

    Expected counts and optional hashes must come from authenticated backup
    evidence. Table names are strictly validated and every table must expose a
    tenant_id column before it is queried.
    """
    if not isinstance(tenant_id, str) or not tenant_id or tenant_id != tenant_id.strip():
        raise ValueError("tenant_id must be a normalized non-empty string")
    schema = _identifier(schema, "schema")
    if not isinstance(expected_table_counts, Mapping):
        raise TypeError("expected_table_counts must be a mapping")
    if expected_schema_sha256 is not None:
        _digest(expected_schema_sha256, "expected_schema_sha256")
    if expected_audit_head_sha256 is not None:
        _digest(expected_audit_head_sha256, "expected_audit_head_sha256")

    expected: dict[str, int] = {}
    for table, count in expected_table_counts.items():
        table = _identifier(table, "table name")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"expected row count for {table} must be a non-negative integer")
        expected[table] = count

    issues: list[str] = []
    actual: dict[str, int] = {}
    audit_entries = 0
    audit_head = "0" * 64

    with connection.transaction():
        connection.execute(
            "SELECT set_config('nexora.tenant_id', %s, true)", (tenant_id,)
        )
        schema_hash = schema_fingerprint(connection, schema=schema)
        if expected_schema_sha256 is not None and schema_hash != expected_schema_sha256:
            issues.append("schema fingerprint mismatch")

        for table, expected_count in sorted(expected.items()):
            has_tenant = connection.execute(
                """SELECT 1 FROM information_schema.columns
                   WHERE table_schema=%s AND table_name=%s AND column_name='tenant_id'""",
                (schema, table),
            ).fetchone()
            if has_tenant is None:
                issues.append(f"{table}: missing tenant_id column or table")
                continue
            query = sql.SQL("SELECT count(*) FROM {}.{} WHERE tenant_id = %s").format(
                sql.Identifier(schema), sql.Identifier(table)
            )
            actual_count = int(connection.execute(query, (tenant_id,)).fetchone()[0])
            actual[table] = actual_count
            if actual_count != expected_count:
                issues.append(
                    f"{table}: expected {expected_count} rows for tenant, found {actual_count}"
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
                          previous_hash, entry_hash, recorded_at
                   FROM nexora.outbox_audit
                   WHERE tenant_id=%s ORDER BY audit_id""",
                (tenant_id,),
            ).fetchall()
            previous = "0" * 64
            for index, row in enumerate(rows, start=1):
                event_id, action, worker_id, lease_token, payload_sha256, stored_previous, entry_hash, recorded_at = row
                if stored_previous != previous:
                    issues.append(f"audit entry {index}: previous hash does not link to prior entry")
                material = {
                    "tenant_id": tenant_id,
                    "event_id": str(event_id),
                    "action": action,
                    "worker_id": str(worker_id),
                    "lease_token": str(lease_token),
                    "payload_sha256": payload_sha256,
                    "recorded_at": recorded_at.isoformat(),
                    "previous_hash": stored_previous,
                }
                calculated = hashlib.sha256(_canonical(material).encode("utf-8")).hexdigest()
                if calculated != entry_hash:
                    issues.append(f"audit entry {index}: entry hash mismatch")
                previous = entry_hash
            audit_entries = len(rows)
            audit_head = previous

        if expected_audit_head_sha256 is not None and audit_head != expected_audit_head_sha256:
            issues.append("audit chain head does not match authenticated backup evidence")

    return RestoreVerificationReport(
        tenant_id=tenant_id,
        schema=schema,
        schema_sha256=schema_hash,
        table_row_counts=actual,
        audit_entries=audit_entries,
        audit_head_sha256=audit_head,
        verified=not issues,
        issues=tuple(issues),
    )
