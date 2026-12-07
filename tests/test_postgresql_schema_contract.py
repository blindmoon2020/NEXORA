from pathlib import Path


def test_postgresql_schema_has_tenant_isolation_and_scale_primitives():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    assert "enable row level security" in sql
    assert "force row level security" in sql
    assert "current_setting(''nexora.tenant_id''" in sql
    assert "partition by range (observed_at)" in sql
    assert "using gin(provenance)" in sql
    assert "on nexora.market_observations(tenant_id, instrument_id, interval_code, observed_at desc)" in sql
    assert "numeric(28, 10)" in sql
    assert "reject_immutable_event_mutation" in sql
    assert "before update or delete on nexora.audit_events" in sql


def test_postgresql_schema_does_not_grant_runtime_bypass_rls():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    assert "bypassrls" not in sql or "never grant bypassrls" in sql
    assert "grant all" not in sql
    assert "create role" not in sql


def test_postgresql_schema_covers_research_risk_approval_and_paper_ledger():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    for table in (
        "research_runs", "model_decisions", "risk_snapshots",
        "human_approvals", "paper_orders", "paper_fills",
    ):
        assert f"create table if not exists nexora.{table}" in sql
    assert "unique (tenant_id, nonce_hash)" in sql
    assert "unique (tenant_id, idempotency_key)" in sql
    assert "unique (tenant_id, provider_execution_ref)" in sql
    assert "foreign key (tenant_id, approval_id)" in sql
    assert "foreign key (tenant_id, order_id)" in sql
    assert "trg_model_decisions_immutable" in sql
    assert "trg_paper_fills_immutable" in sql


def test_every_tenant_owned_table_is_in_forced_rls_policy_list():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    policy_block = sql.split("foreach table_name in array array[", 1)[1].split("]", 1)[0]
    for table in (
        "tenant_memberships", "market_observations", "market_observations_default", "portfolios",
        "portfolio_positions", "audit_events", "research_runs",
        "model_decisions", "risk_snapshots", "human_approvals",
        "paper_orders", "paper_fills",
    ):
        assert f"'{table}'" in policy_block


def test_market_observation_ingestion_time_is_not_limited_by_arbitrary_lookback():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    assert "check (fetched_at >= observed_at)" in sql
    assert "interval '365 days'" not in sql


def test_approval_and_paper_order_state_are_database_guarded():
    sql = Path("db/postgresql/0001_core.sql").read_text(encoding="utf-8").lower()
    assert "guard_approval_consumption" in sql
    assert "approval evidence is immutable except for one-time consumption" in sql
    assert "guard_paper_order_transition" in sql
    assert "paper order decision fields are immutable" in sql
    assert "invalid paper order status transition" in sql


def test_data_entitlements_are_tenant_scoped_and_explicit():
    sql = Path("db/postgresql/0002_data_entitlements.sql").read_text(encoding="utf-8").lower()
    assert "create table if not exists nexora.data_entitlements" in sql
    assert "agreement_hash char(64) not null" in sql
    assert "cardinality(instrument_scope) > 0" in sql
    assert "cardinality(purpose_scope) > 0" in sql
    assert "allow_external_ai" in sql
    assert "allow_redistribution" in sql
    assert "enable row level security" in sql
    assert "force row level security" in sql
    assert "create policy tenant_isolation" in sql
