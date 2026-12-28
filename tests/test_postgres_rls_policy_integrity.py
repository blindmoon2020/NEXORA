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
                    COALESCE(qual,'') ILIKE '%current_setting%nexora.tenant_id%'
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
            (
                qual is None
                or "nexora_private.current_tenant_id()" in qual
            )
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


@pytest.mark.skipif(
    not os.getenv("NEXORA_TEST_POSTGRES_DSN"),
    reason="NEXORA_TEST_POSTGRES_DSN is not configured",
)
def test_security_definer_routines_have_pinned_search_path_and_non_bypass_owners():
    import psycopg

    with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"]) as connection:
        routines = connection.execute(
            """SELECT n.nspname,p.oid::regprocedure::text,owner.rolname,
                      owner.rolcanlogin,owner.rolsuper,owner.rolbypassrls,
                      owner.rolinherit,p.proconfig,
                      EXISTS (
                        SELECT 1
                          FROM aclexplode(COALESCE(
                               p.proacl,acldefault('f',p.proowner)
                          )) acl
                         WHERE acl.grantee=0 AND acl.privilege_type='EXECUTE'
                      ) AS public_execute
                 FROM pg_proc p
                 JOIN pg_namespace n ON n.oid=p.pronamespace
                 JOIN pg_roles owner ON owner.oid=p.proowner
                WHERE n.nspname IN ('nexora','nexora_private')
                  AND p.prosecdef
                ORDER BY n.nspname,p.oid"""
        ).fetchall()
        assert routines, "expected reviewed NEXORA SECURITY DEFINER routines"
        failures = []
        for schema, signature, owner, can_login, superuser, bypass_rls, inherit, config, public_execute in routines:
            settings = config or []
            search_paths = [
                setting.split("=", 1)[1]
                for setting in settings
                if setting.startswith("search_path=")
            ]
            if (
                can_login or superuser or bypass_rls or inherit
                or len(search_paths) != 1
                or "public" in search_paths[0].split(",")
                or public_execute
            ):
                failures.append({
                    "schema": schema,
                    "routine": signature,
                    "owner": owner,
                    "can_login": can_login,
                    "superuser": superuser,
                    "bypass_rls": bypass_rls,
                    "inherit": inherit,
                    "config": settings,
                    "public_execute": public_execute,
                })
        assert failures == [], f"unsafe SECURITY DEFINER catalog entries: {failures}"
