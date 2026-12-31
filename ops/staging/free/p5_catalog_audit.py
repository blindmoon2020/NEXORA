"""Read-only PostgreSQL catalog evidence for NEXORA P5 tenant isolation.

Run after all migrations and ops/staging/free/worker-roles.sql have been applied.
The script never changes database state and never emits passwords, DSNs or row data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path


RUNTIME_ROLES = (
    "nexora_runtime",
    "nexora_operations_runtime",
    "nexora_api_runtime",
    "nexora_market_data_runtime",
)


QUERIES = {
    "roles": """
        SELECT rolname, rolsuper, rolbypassrls, rolinherit, rolcanlogin
        FROM pg_roles
        WHERE rolname = ANY(%s)
        ORDER BY rolname
    """,
    "memberships": """
        SELECT parent.rolname AS granted_role, member.rolname AS member_role,
               m.admin_option, m.inherit_option, m.set_option
        FROM pg_auth_members AS m
        JOIN pg_roles AS parent ON parent.oid = m.roleid
        JOIN pg_roles AS member ON member.oid = m.member
        WHERE member.rolname = ANY(%s) OR parent.rolname = ANY(%s)
        ORDER BY member.rolname, parent.rolname
    """,
    "tenant_tables": """
        SELECT n.nspname AS schema_name, c.relname AS table_name,
               pg_get_userbyid(c.relowner) AS owner,
               c.relkind, c.relrowsecurity AS rls_enabled,
               c.relforcerowsecurity AS force_rls,
               (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid) AS policy_count,
               EXISTS (SELECT 1 FROM pg_inherits h WHERE h.inhrelid = c.oid) AS is_partition
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'nexora'
          AND c.relkind IN ('r','p')
          AND EXISTS (
              SELECT 1 FROM pg_attribute a
              WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
                AND a.attnum > 0 AND NOT a.attisdropped
          )
        ORDER BY n.nspname, c.relname
    """,
    "private_tenant_tables": """
        SELECT n.nspname AS schema_name, c.relname AS table_name,
               pg_get_userbyid(c.relowner) AS owner,
               c.relkind, c.relrowsecurity AS rls_enabled,
               c.relforcerowsecurity AS force_rls,
               (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid) AS policy_count
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'nexora_private'
          AND c.relkind IN ('r','p')
          AND EXISTS (
              SELECT 1 FROM pg_attribute a
              WHERE a.attrelid = c.oid AND a.attname = 'tenant_id'
                AND a.attnum > 0 AND NOT a.attisdropped
          )
        ORDER BY n.nspname, c.relname
    """,
    "policies": """
        SELECT n.nspname AS schema_name, c.relname AS table_name,
               p.polname AS policy_name, p.polcmd AS command,
               p.polpermissive AS permissive,
               ARRAY(
                   SELECT CASE WHEN role_oid = 0 THEN 'PUBLIC'
                               ELSE pg_get_userbyid(role_oid) END
                   FROM unnest(p.polroles) AS role_oid
                   ORDER BY 1
               ) AS roles,
               pg_get_expr(p.polqual, p.polrelid) AS using_expression,
               pg_get_expr(p.polwithcheck, p.polrelid) AS check_expression
        FROM pg_policy AS p
        JOIN pg_class AS c ON c.oid = p.polrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname IN ('nexora','nexora_private')
        ORDER BY n.nspname, c.relname, p.polname
    """,
    "security_definer_functions": """
        SELECT n.nspname AS schema_name, p.proname AS function_name,
               pg_get_function_identity_arguments(p.oid) AS identity_arguments,
               pg_get_userbyid(p.proowner) AS owner,
               p.prosecdef AS security_definer,
               COALESCE(array_to_string(p.proconfig, ','), '') AS function_settings,
               ARRAY(
                   SELECT
                       (CASE WHEN acl.grantee = 0 THEN 'PUBLIC'
                             ELSE pg_get_userbyid(acl.grantee) END)
                       || ':' || acl.privilege_type
                       || CASE WHEN acl.is_grantable THEN ':grantable' ELSE '' END
                   FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) AS acl
                   WHERE acl.privilege_type = 'EXECUTE'
                   ORDER BY 1
               ) AS execute_grants,
               pg_get_functiondef(p.oid) AS definition
        FROM pg_proc AS p
        JOIN pg_namespace AS n ON n.oid = p.pronamespace
        WHERE p.prosecdef
          AND (
              n.nspname IN ('nexora','nexora_private')
              OR EXISTS (
                  SELECT 1
                    FROM pg_trigger AS attached
                    JOIN pg_class AS relation ON relation.oid=attached.tgrelid
                    JOIN pg_namespace AS relation_schema ON relation_schema.oid=relation.relnamespace
                   WHERE attached.tgfoid=p.oid
                     AND NOT attached.tgisinternal
                     AND relation_schema.nspname IN ('nexora','nexora_private')
              )
          )
        ORDER BY n.nspname, p.proname, identity_arguments
    """,
    "triggers": """
        SELECT n.nspname AS schema_name, c.relname AS table_name,
               t.tgname AS trigger_name, t.tgenabled AS enabled_state,
               trigger_schema.nspname AS trigger_function_schema,
               p.proname AS trigger_function_name,
               pg_get_function_identity_arguments(p.oid) AS trigger_function_identity_arguments,
               COALESCE(array_to_string(p.proconfig, ','), '') AS trigger_function_settings,
               pg_get_userbyid(p.proowner) AS trigger_function_owner,
               p.prosecdef AS trigger_function_security_definer,
               pg_get_functiondef(p.oid) AS trigger_function_definition,
               pg_get_triggerdef(t.oid, true) AS definition
        FROM pg_trigger AS t
        JOIN pg_class AS c ON c.oid = t.tgrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_proc AS p ON p.oid = t.tgfoid
        JOIN pg_namespace AS trigger_schema ON trigger_schema.oid = p.pronamespace
        WHERE NOT t.tgisinternal
          AND n.nspname IN ('nexora','nexora_private')
        ORDER BY n.nspname, c.relname, t.tgname
    """,
    "runtime_table_grants": """
        SELECT grantee, table_schema, table_name, privilege_type
        FROM information_schema.role_table_grants
        WHERE table_schema IN ('nexora','nexora_private')
          AND grantee = ANY(%s)
        ORDER BY grantee, table_schema, table_name, privilege_type
    """,
    "schema_create_grants": """
        SELECT n.nspname AS schema_name,
               pg_get_userbyid(n.nspowner) AS owner,
               ARRAY(
                   SELECT CASE WHEN acl.grantee = 0 THEN 'PUBLIC'
                               ELSE pg_get_userbyid(acl.grantee) END
                   FROM aclexplode(COALESCE(n.nspacl, acldefault('n', n.nspowner))) AS acl
                   WHERE acl.privilege_type = 'CREATE'
                   ORDER BY 1
               ) AS create_grantees
        FROM pg_namespace AS n
        WHERE left(n.nspname, 3) <> 'pg_'
          AND n.nspname <> 'information_schema'
        ORDER BY n.nspname
    """,
}


def _fetch(connection, query: str, params: tuple = ()) -> list[dict]:
    cursor = connection.execute(query, params)
    columns = [item.name for item in cursor.description]
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def trigger_function_inventory(triggers: list[dict]) -> list[dict]:
    """Deduplicate trigger functions and retain every attached trigger reference."""
    inventory = {}
    for trigger in triggers:
        key = (
            trigger["trigger_function_schema"],
            trigger["trigger_function_name"],
            trigger["trigger_function_identity_arguments"],
        )
        entry = inventory.setdefault(key, {
            "schema_name": trigger["trigger_function_schema"],
            "function_name": trigger["trigger_function_name"],
            "identity_arguments": trigger["trigger_function_identity_arguments"],
            "owner": trigger["trigger_function_owner"],
            "security_definer": trigger["trigger_function_security_definer"],
            "function_settings": trigger["trigger_function_settings"],
            "definition": trigger["trigger_function_definition"],
            "attached_triggers": [],
        })
        entry["attached_triggers"].append({
            "schema_name": trigger["schema_name"],
            "table_name": trigger["table_name"],
            "trigger_name": trigger["trigger_name"],
        })
    return [
        {**entry, "attached_triggers": sorted(
            entry["attached_triggers"],
            key=lambda item: (item["schema_name"], item["table_name"], item["trigger_name"]),
        )}
        for _, entry in sorted(inventory.items())
    ]


def build_snapshot(connection) -> dict:
    roles = _fetch(connection, QUERIES["roles"], (list(RUNTIME_ROLES),))
    memberships = _fetch(
        connection, QUERIES["memberships"],
        (list(RUNTIME_ROLES), list(RUNTIME_ROLES)),
    )
    tables = _fetch(connection, QUERIES["tenant_tables"])
    private_tables = _fetch(connection, QUERIES["private_tenant_tables"])
    policies = _fetch(connection, QUERIES["policies"])
    functions = _fetch(connection, QUERIES["security_definer_functions"])
    triggers = _fetch(connection, QUERIES["triggers"])
    trigger_functions = trigger_function_inventory(triggers)
    grants = _fetch(connection, QUERIES["runtime_table_grants"], (list(RUNTIME_ROLES),))
    schema_create_grants = _fetch(connection, QUERIES["schema_create_grants"])
    server = _fetch(
        connection,
        "SELECT current_setting('server_version') AS server_version, "
        "current_database() AS database_name, current_user AS audit_database_role",
    )[0]
    return {
        "schema_version": 3,
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "commit_sha": os.environ.get("GITHUB_SHA", "local-or-unspecified"),
        "server": server,
        "runtime_roles": roles,
        "runtime_role_memberships": memberships,
        "tenant_owned_tables": tables,
        "private_tenant_tables": private_tables,
        "rls_policies": policies,
        "security_definer_functions": functions,
        "triggers": triggers,
        "trigger_functions": trigger_functions,
        "runtime_table_grants": grants,
        "schema_create_grants": schema_create_grants,
    }


def _has_dynamic_sql_candidate(definition: str) -> bool:
    """Conservative lexical screen; candidates require manual review, not auto execution."""
    source = re.sub(r"--[^\n]*|/\*.*?\*/", " ", definition or "", flags=re.DOTALL)
    return bool(re.search(r"\bEXECUTE\b|\bformat\s*\(", source, flags=re.IGNORECASE))


def invariant_findings(snapshot: dict) -> list[str]:
    findings: list[str] = []
    roles = {row["rolname"]: row for row in snapshot["runtime_roles"]}
    for name in RUNTIME_ROLES:
        row = roles.get(name)
        if row is None:
            findings.append(f"missing_runtime_role:{name}")
            continue
        if row["rolsuper"] or row["rolbypassrls"] or row["rolinherit"]:
            findings.append(f"unsafe_runtime_role_attributes:{name}")
    for row in snapshot["runtime_role_memberships"]:
        if row["member_role"] in RUNTIME_ROLES:
            findings.append(
                f"runtime_role_has_membership:{row['member_role']}->{row['granted_role']}"
            )
    for row in snapshot["tenant_owned_tables"]:
        if not row["rls_enabled"] or not row["force_rls"] or row["policy_count"] < 1:
            findings.append(
                f"tenant_table_rls_incomplete:{row['schema_name']}.{row['table_name']}"
            )
        if row["owner"] in RUNTIME_ROLES:
            findings.append(
                f"runtime_role_owns_tenant_table:{row['owner']}:{row['table_name']}"
            )
    for row in snapshot["private_tenant_tables"]:
        if row["owner"] in RUNTIME_ROLES:
            findings.append(
                f"runtime_role_owns_private_tenant_table:{row['owner']}:{row['table_name']}"
            )
    for row in snapshot["runtime_table_grants"]:
        if row["table_schema"] == "nexora_private":
            findings.append(
                f"runtime_role_has_direct_private_table_grant:{row['grantee']}:{row['table_name']}:{row['privilege_type']}"
            )
    schema_grants = {row["schema_name"]: row for row in snapshot["schema_create_grants"]}
    for row in snapshot["security_definer_functions"]:
        settings = str(row["function_settings"] or "").replace(" ", "").lower()
        parts = settings.split(",")
        search_path_parts = []
        for index, part in enumerate(parts):
            if part.startswith("search_path="):
                search_path_parts = [part.split("=", 1)[1]] + [
                    item for item in parts[index + 1:] if "=" not in item
                ]
                break
        normalized_path = [part.strip('"') for part in search_path_parts]
        if not normalized_path or normalized_path[0] != "pg_catalog":
            findings.append(
                f"security_definer_search_path_not_pinned:{row['schema_name']}.{row['function_name']}"
            )
        for schema_name in normalized_path[1:]:
            if schema_name == "$user" or schema_name not in schema_grants:
                findings.append(
                    f"security_definer_search_path_schema_unresolved:{row['schema_name']}.{row['function_name']}:{schema_name}"
                )
                continue
            schema_row = schema_grants[schema_name]
            unsafe_grantees = set(schema_row["create_grantees"] or ()) & {"PUBLIC", *RUNTIME_ROLES}
            if schema_row["owner"] in RUNTIME_ROLES or unsafe_grantees:
                findings.append(
                    f"security_definer_search_path_schema_writable_by_runtime:{row['schema_name']}.{row['function_name']}:{schema_name}"
                )
        if any(grant.startswith("PUBLIC:EXECUTE") for grant in row["execute_grants"]):
            findings.append(
                f"security_definer_public_execute:{row['schema_name']}.{row['function_name']}"
            )
        if not row.get("definition"):
            findings.append(
                f"security_definer_definition_missing:{row['schema_name']}.{row['function_name']}"
            )
        elif _has_dynamic_sql_candidate(row["definition"]):
            findings.append(
                f"security_definer_dynamic_sql_requires_review:{row['schema_name']}.{row['function_name']}"
            )
        if row["owner"] in RUNTIME_ROLES:
            findings.append(
                f"runtime_role_owns_security_definer:{row['owner']}:{row['function_name']}"
            )
    for row in snapshot["triggers"]:
        trigger_ref = f"{row['schema_name']}.{row['table_name']}.{row['trigger_name']}"
        if row["enabled_state"] not in {"O", "A"}:
            findings.append(f"tenant_trigger_not_enabled:{trigger_ref}:{row['enabled_state']}")
        if row["trigger_name"].startswith("nexora_test_"):
            findings.append(f"test_fixture_trigger_remains:{trigger_ref}")
        function_schema = row["trigger_function_schema"]
        if function_schema not in {"nexora", "nexora_private"}:
            findings.append(
                f"tenant_trigger_function_outside_trusted_schema:{trigger_ref}:{function_schema}.{row['trigger_function_name']}"
            )
        if row["trigger_function_owner"] in RUNTIME_ROLES:
            findings.append(
                f"runtime_role_owns_tenant_trigger_function:{row['trigger_function_owner']}:{trigger_ref}"
            )
        if row["trigger_function_security_definer"]:
            if function_schema not in {"nexora", "nexora_private"}:
                findings.append(
                    f"tenant_trigger_security_definer_outside_trusted_schema:{trigger_ref}:{function_schema}.{row['trigger_function_name']}"
                )
            settings = str(row["trigger_function_settings"] or "").replace(" ", "").lower()
            search_path = next(
                (part.split("=", 1)[1] for part in settings.split(",") if part.startswith("search_path=")),
                "",
            )
            if not search_path.startswith("pg_catalog"):
                findings.append(
                    f"tenant_trigger_security_definer_search_path_unpinned:{trigger_ref}:{function_schema}.{row['trigger_function_name']}"
                )
    for row in snapshot.get("trigger_functions", []):
        function_ref = f"{row['schema_name']}.{row['function_name']}"
        if row["function_name"].startswith("nexora_test_"):
            findings.append(f"test_fixture_trigger_function_remains:{function_ref}")
        if not row.get("definition"):
            findings.append(f"tenant_trigger_function_definition_missing:{function_ref}")
        elif _has_dynamic_sql_candidate(row["definition"]):
            findings.append(f"tenant_trigger_function_dynamic_sql_requires_review:{function_ref}")
    for row in snapshot["rls_policies"]:
        expression = " ".join(
            str(row.get(field) or "")
            for field in ("using_expression", "check_expression")
        ).lower()
        if "current_setting('nexora.tenant_id'" in expression:
            findings.append(
                f"legacy_mutable_tenant_guc_policy:{row['schema_name']}.{row['table_name']}.{row['policy_name']}"
            )
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="p5-tenant-isolation-catalog.json")
    parser.add_argument("--assert-invariants", action="store_true")
    args = parser.parse_args()

    dsn = os.environ.get("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        parser.error("NEXORA_TEST_POSTGRES_DSN must be configured")
    import psycopg

    with psycopg.connect(dsn) as connection:
        snapshot = build_snapshot(connection)
    findings = invariant_findings(snapshot)
    snapshot["automated_invariant_findings"] = findings
    raw = (json.dumps(snapshot, sort_keys=True, indent=2, default=str) + "\n").encode("utf-8")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{digest}  {output.name}\\n", encoding="utf-8"
    )
    print(f"catalog_snapshot={output}")
    print(f"catalog_snapshot_sha256={digest}")
    print(f"tenant_owned_tables={len(snapshot['tenant_owned_tables'])}")
    print(f"rls_policies={len(snapshot['rls_policies'])}")
    print(f"security_definer_functions={len(snapshot['security_definer_functions'])}")
    print(f"triggers={len(snapshot['triggers'])}")
    print(f"unique_trigger_functions={len(snapshot['trigger_functions'])}")
    print(f"security_definer_trigger_functions={sum(bool(row['security_definer']) for row in snapshot['trigger_functions'])}")
    print(f"automated_invariant_findings={len(findings)}")
    for finding in findings:
        print(f"FINDING {finding}")
    if args.assert_invariants and findings:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
