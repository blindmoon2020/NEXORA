from pathlib import Path


def test_postgresql_schema_has_tenant_isolation_and_scale_primitives():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    assert "enable row level security" in sql
    assert "force row level security" in sql
    assert "current_setting(''nexora.tenant_id''" in sql
    assert "partition by range (observed_at)" in sql
    assert "using gin(provenance)" in sql
    assert "on nexora.market_observations(tenant_id, instrument_id, interval_code, observed_at desc)" in sql
    assert "numeric(28,10)" in sql
    assert "reject_audit_mutation" in sql
    assert "before update or delete on nexora.audit_events" in sql


def test_postgresql_schema_does_not_grant_runtime_bypass_rls():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    assert "bypassrls" not in sql or "never grant bypassrls" in sql
    assert "grant all" not in sql
    assert "create role" not in sql
