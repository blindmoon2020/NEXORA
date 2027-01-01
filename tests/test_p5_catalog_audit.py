"""Unit tests for fail-closed PostgreSQL P5 catalog invariants."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


MODULE_PATH = Path("ops/staging/free/p5_catalog_audit.py")
SPEC = importlib.util.spec_from_file_location("nexora_p5_catalog_audit_unit", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def _snapshot(*, schema_owner="nexora_security_owner", create_grantees=()):
    return {
        "runtime_roles": [
            {
                "rolname": name,
                "rolsuper": False,
                "rolbypassrls": False,
                "rolinherit": False,
            }
            for name in AUDIT.RUNTIME_ROLES
        ],
        "runtime_role_memberships": [],
        "tenant_owned_tables": [],
        "private_tenant_tables": [],
        "runtime_table_grants": [],
        "rls_policies": [],
        "security_definer_functions": [
            {
                "schema_name": "nexora",
                "function_name": "unit_test_function",
                "owner": "nexora_security_owner",
                "function_settings": "search_path=pg_catalog,nexora_private",
                "execute_grants": [],
                "definition": "CREATE FUNCTION nexora.unit_test_function() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
            }
        ],
        "triggers": [],
        "schema_create_grants": [
            {
                "schema_name": "nexora_private",
                "owner": schema_owner,
                "create_grantees": list(create_grantees),
            }
        ],
    }


@pytest.mark.parametrize("grantee", ["PUBLIC", "nexora_api_runtime", "nexora_runtime"])
def test_security_definer_search_path_rejects_untrusted_schema_create(grantee):
    findings = AUDIT.invariant_findings(_snapshot(create_grantees=(grantee,)))
    assert any(
        finding.startswith("security_definer_search_path_schema_writable_by_runtime:")
        for finding in findings
    )


def test_security_definer_search_path_rejects_runtime_owned_schema():
    findings = AUDIT.invariant_findings(
        _snapshot(schema_owner="nexora_market_data_runtime")
    )
    assert any(
        finding.startswith("security_definer_search_path_schema_writable_by_runtime:")
        for finding in findings
    )


def test_security_definer_search_path_accepts_pinned_nonwritable_schema():
    assert AUDIT.invariant_findings(_snapshot()) == []


def test_security_definer_search_path_rejects_unresolved_schema():
    snapshot = _snapshot()
    snapshot["security_definer_functions"][0]["function_settings"] = (
        "search_path=pg_catalog,missing_schema"
    )
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("security_definer_search_path_schema_unresolved:")
        for finding in findings
    )


def _trigger(**overrides):
    row = {
        "schema_name": "nexora",
        "table_name": "tenant_rows",
        "trigger_name": "tenant_rows_guard",
        "enabled_state": "O",
        "trigger_function_schema": "nexora",
        "trigger_function_name": "guard_tenant_rows",
        "trigger_function_identity_arguments": "",
        "trigger_function_settings": "search_path=pg_catalog,nexora",
        "trigger_function_owner": "nexora_security_owner",
        "trigger_function_security_definer": True,
        "trigger_function_definition": "CREATE FUNCTION ...",
        "definition": "CREATE TRIGGER tenant_rows_guard ...",
    }
    row.update(overrides)
    return row


def test_tenant_trigger_audit_accepts_enabled_trusted_security_definer():
    snapshot = _snapshot()
    snapshot["triggers"] = [_trigger()]
    assert AUDIT.invariant_findings(snapshot) == []


def test_tenant_trigger_audit_rejects_security_definer_outside_trusted_schema():
    snapshot = _snapshot()
    snapshot["triggers"] = [
        _trigger(trigger_function_schema="public")
    ]
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("tenant_trigger_function_outside_trusted_schema:")
        for finding in findings
    )
    assert any(
        finding.startswith("tenant_trigger_security_definer_outside_trusted_schema:")
        for finding in findings
    )


def test_tenant_trigger_audit_rejects_non_security_definer_outside_trusted_schema():
    snapshot = _snapshot()
    snapshot["triggers"] = [
        _trigger(trigger_function_schema="public", trigger_function_security_definer=False)
    ]
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("tenant_trigger_function_outside_trusted_schema:")
        for finding in findings
    )


def test_tenant_trigger_audit_rejects_leftover_test_fixture_trigger():
    snapshot = _snapshot()
    snapshot["triggers"] = [_trigger(trigger_name="nexora_test_leftover")]
    findings = AUDIT.invariant_findings(snapshot)
    assert any(finding.startswith("test_fixture_trigger_remains:") for finding in findings)


def test_trigger_function_inventory_rejects_dynamic_sql_candidate():
    snapshot = _snapshot()
    row = _trigger(trigger_function_definition="CREATE FUNCTION x() RETURNS trigger AS $ BEGIN EXECUTE 'SELECT 1'; RETURN NEW; END $ LANGUAGE plpgsql")
    snapshot["triggers"] = [row]
    snapshot["trigger_functions"] = AUDIT.trigger_function_inventory([row])
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("tenant_trigger_function_dynamic_sql_requires_review:")
        for finding in findings
    )


def test_trigger_function_inventory_deduplicates_shared_trigger_functions():
    first = _trigger(trigger_name="first_guard")
    second = _trigger(trigger_name="second_guard", table_name="other_rows")
    inventory = AUDIT.trigger_function_inventory([first, second])
    assert len(inventory) == 1
    assert len(inventory[0]["attached_triggers"]) == 2
    assert inventory[0]["function_name"] == "guard_tenant_rows"


def test_tenant_trigger_audit_rejects_unpinned_security_definer_search_path():
    snapshot = _snapshot()
    snapshot["triggers"] = [
        _trigger(trigger_function_settings="search_path=public,nexora")
    ]
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("tenant_trigger_security_definer_search_path_unpinned:")
        for finding in findings
    )


def test_tenant_trigger_audit_rejects_disabled_trigger():
    snapshot = _snapshot()
    snapshot["triggers"] = [_trigger(enabled_state="D")]
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("tenant_trigger_not_enabled:")
        for finding in findings
    )


def test_tenant_trigger_audit_rejects_runtime_owned_trigger_function():
    snapshot = _snapshot()
    snapshot["triggers"] = [
        _trigger(trigger_function_owner="nexora_api_runtime")
    ]
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("runtime_role_owns_tenant_trigger_function:")
        for finding in findings
    )


def test_security_definer_inventory_flags_dynamic_sql_candidate():
    snapshot = _snapshot()
    snapshot["security_definer_functions"][0]["definition"] = (
        "CREATE FUNCTION nexora.unit_test_function() RETURNS void "
        "LANGUAGE plpgsql AS $$ BEGIN EXECUTE format('SELECT %I', 'x'); END $$"
    )
    findings = AUDIT.invariant_findings(snapshot)
    assert any(
        finding.startswith("security_definer_dynamic_sql_requires_review:")
        for finding in findings
    )
