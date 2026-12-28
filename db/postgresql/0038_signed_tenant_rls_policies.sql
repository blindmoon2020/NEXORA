-- NEXORA migration 0038: bind every tenant RLS policy to verified signed context.
-- Earlier migrations used a transaction-local custom GUC directly in some policies.
-- Custom GUCs are caller-settable; they are not an authorization boundary.
-- Preserve policy names, commands, roles and non-tenant predicates while replacing
-- only the mutable tenant GUC expression with the signed-context verifier.

DO $signed_rls$
DECLARE
    policy_row record;
    v_qual text;
    v_check text;
    v_sql text;
    v_replacements integer := 0;
BEGIN
    FOR policy_row IN
        SELECT schemaname,tablename,policyname,qual,with_check
          FROM pg_policies
         WHERE schemaname='nexora'
           AND (
               COALESCE(qual,'') ~* 'current_setting\\s*\\(\\s*''nexora\\.tenant_id'''
               OR COALESCE(with_check,'') ~* 'current_setting\\s*\\(\\s*''nexora\\.tenant_id'''
           )
         ORDER BY tablename,policyname
    LOOP
        v_qual := CASE WHEN policy_row.qual IS NULL THEN NULL ELSE
            regexp_replace(
                policy_row.qual,
                'current_setting\\s*\\(\\s*''nexora\\.tenant_id''(::text)?\\s*,\\s*true\\s*\\)',
                'nexora_private.current_tenant_id()',
                'gi'
            )
        END;
        v_check := CASE WHEN policy_row.with_check IS NULL THEN NULL ELSE
            regexp_replace(
                policy_row.with_check,
                'current_setting\\s*\\(\\s*''nexora\\.tenant_id''(::text)?\\s*,\\s*true\\s*\\)',
                'nexora_private.current_tenant_id()',
                'gi'
            )
        END;

        IF v_qual IS NOT DISTINCT FROM policy_row.qual
           AND v_check IS NOT DISTINCT FROM policy_row.with_check THEN
            RAISE EXCEPTION 'could not rewrite mutable tenant GUC in policy %.%',
                policy_row.tablename,policy_row.policyname;
        END IF;

        v_sql := format('ALTER POLICY %I ON %I.%I',
            policy_row.policyname,policy_row.schemaname,policy_row.tablename);
        IF v_qual IS NOT NULL THEN
            v_sql := v_sql || format(' USING (%s)',v_qual);
        END IF;
        IF v_check IS NOT NULL THEN
            v_sql := v_sql || format(' WITH CHECK (%s)',v_check);
        END IF;
        EXECUTE v_sql;
        v_replacements := v_replacements + 1;
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM pg_policies
         WHERE schemaname='nexora'
           AND (
               COALESCE(qual,'') ~* 'current_setting\\s*\\(\\s*''nexora\\.tenant_id'''
               OR COALESCE(with_check,'') ~* 'current_setting\\s*\\(\\s*''nexora\\.tenant_id'''
           )
    ) THEN
        RAISE EXCEPTION 'one or more NEXORA RLS policies still trust the mutable tenant GUC';
    END IF;

    -- All tenant-owned relations in the application schema must force RLS,
    -- including parents and partitions. Private-schema control tables are
    -- governed separately by owner/ACL boundaries.
    IF EXISTS (
        SELECT 1
          FROM pg_class c
          JOIN pg_namespace n ON n.oid=c.relnamespace
          JOIN pg_attribute a ON a.attrelid=c.oid
         WHERE n.nspname='nexora'
           AND c.relkind IN ('r','p')
           AND a.attname='tenant_id'
           AND NOT a.attisdropped
           AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity)
    ) THEN
        RAISE EXCEPTION 'a tenant-owned NEXORA relation does not ENABLE and FORCE ROW LEVEL SECURITY';
    END IF;

    RAISE NOTICE '0038: rewrote % tenant policies to verified signed context',v_replacements;
END
$signed_rls$;
