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
