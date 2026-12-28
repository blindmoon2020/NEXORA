from __future__ import annotations

import os

import pytest


@pytest.mark.skipif(
    not os.getenv("NEXORA_TEST_POSTGRES_DSN"),
    reason="NEXORA_TEST_POSTGRES_DSN is not configured",
)
def test_postgres_tenant_policies_use_verified_context_not_mutable_guc():
    import psycopg

    with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"]) as connection:
        mutable = connection.execute(
            """SELECT schemaname,tablename,policyname,qual,with_check
                 FROM pg_policies
                WHERE schemaname='nexora'
                  AND (
                    COALESCE(qual,'') ILIKE '%current_setting% n exora%'
                    OR COALESCE(qual,'') ILIKE '%current_setting%nexora.tenant_id%'
                    OR COALESCE(with_check,'') ILIKE '%current_setting%nexora.tenant_id%'
                  )"""
        ).fetchall()
        assert mutable == []

        policies = connection.execute(
            """SELECT qual,with_check
                 FROM pg_policies
                WHERE schemaname='nexora'
                  AND (
                    COALESCE(qual,'') ILIKE '%tenant_id%'
                    OR COALESCE(with_check,'') ILIKE '%tenant_id%'
                  )"""
        ).fetchall()
        assert policies
        assert all(
            "nexora_private.current_tenant_id()" in (qual or "")
            and (
                with_check is None
                or "nexora_private.current_tenant_id()" in with_check
            )
            for qual, with_check in policies
        )

        missing_rls = connection.execute(
            """SELECT c.relname
                 FROM pg_class c
                 JOIN pg_namespace n ON n.oid=c.relnamespace
                 JOIN pg_attribute a ON a.attrelid=c.oid
                WHERE n.nspname='nexora'
                  AND c.relkind IN ('r','p')
                  AND a.attname='tenant_id'
                  AND NOT a.attisdropped
                  AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity)"""
        ).fetchall()
        assert missing_rls == []

        roles = connection.execute(
            """SELECT rolname,rolsuper,rolbypassrls,rolinherit,rolcreaterole,
                      rolcreatedb,rolcanlogin
                 FROM pg_roles
                WHERE rolname IN (
                  'nexora_runtime','nexora_operations_runtime',
                  'nexora_api_runtime','nexora_market_data_runtime'
                )
                ORDER BY rolname"""
        ).fetchall()
        assert len(roles) == 4
        assert all(
            not superuser and not bypassrls and not inherit
            and not createrole and not createdb and not canlogin
            for _,superuser,bypassrls,inherit,createrole,createdb,canlogin in roles
        )
