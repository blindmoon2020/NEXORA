-- Read-only NEXORA Stage 5 runtime-security audit.
-- Run after all migrations and the reviewed worker-roles.sql provisioning script.
-- Example:
--   psql "$NEXORA_SECURITY_AUDIT_DSN" -v ON_ERROR_STOP=1 -c "BEGIN READ ONLY" \
--     -f ops/staging/free/audit-runtime-security.sql -c "COMMIT"
-- The auditor login needs catalog visibility; it must not be a superuser.
-- This script reads PostgreSQL catalogs/ACLs only and never modifies data.

DO $audit$
DECLARE
    v_role text;
    v_table text;
    v_sequence text;
    v_relation_oid oid;
    v_rights_relation_oid oid;
    v_sequence_oid oid;
    v_function_oid oid;
    v_violations text[] := ARRAY[]::text[];
    v_actual_columns text[];
    v_expected_worker_columns text[] := ARRAY[
        'attempts','available_at','delivered_at','lease_token',
        'lease_until','state','updated_at','worker_id'
    ];
    v_expected_release_columns text[] := ARRAY[
        'release_evidence_sha256','released_at','released_by'
    ];
    v_runtime_roles text[] := ARRAY[
        'nexora_runtime','nexora_operations_runtime','nexora_api_runtime',
        'nexora_market_data_runtime'
    ];
    v_append_only_tables text[] := ARRAY[
        'audit_events','model_decisions','paper_fills','paper_accounting_fills',
        'paper_accounting_audit','outbox_audit','backup_restore_evidence',
        'dataset_snapshots','point_in_time_universe','corporate_action_revisions',
        'research_experiment_registrations','research_experiment_evaluations',
        'public_series_rights_approvals'
    ];
BEGIN
    -- Runtime and security-owner roles must be inert NOLOGIN capability roles.
    FOREACH v_role IN ARRAY ARRAY[
        'nexora_runtime','nexora_operations_runtime',
        'nexora_api_runtime','nexora_security_owner'
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=v_role) THEN
            v_violations := array_append(v_violations,format('missing role %s',v_role));
        ELSIF EXISTS (
            SELECT 1 FROM pg_roles
             WHERE rolname=v_role
               AND (rolcanlogin OR rolsuper OR rolbypassrls OR rolinherit
                    OR rolcreaterole OR rolcreatedb OR rolreplication)
        ) THEN
            v_violations := array_append(v_violations,format('unsafe role flags: %s',v_role));
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM pg_auth_members membership
        JOIN pg_roles member_role ON member_role.oid=membership.member
        WHERE member_role.rolname=ANY(v_runtime_roles)
    ) THEN
        v_violations := array_append(v_violations,'runtime role inherits membership from another role');
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_auth_members membership
        JOIN pg_roles member_role ON member_role.oid=membership.member
        WHERE member_role.rolname='nexora_security_owner'
    ) OR EXISTS (
        SELECT 1 FROM pg_auth_members membership
        JOIN pg_roles granted_role ON granted_role.oid=membership.roleid
        WHERE granted_role.rolname='nexora_security_owner'
    ) THEN
        v_violations := array_append(v_violations,'security-owner role has membership edges');
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_auth_members membership
          JOIN pg_roles runtime_role ON runtime_role.oid=membership.roleid
          JOIN pg_roles login_role ON login_role.oid=membership.member
         WHERE runtime_role.rolname=ANY(v_runtime_roles)
           AND (NOT login_role.rolcanlogin OR login_role.rolsuper
                OR login_role.rolbypassrls OR login_role.rolinherit
                OR membership.admin_option OR membership.inherit_option
                OR NOT membership.set_option)
    ) THEN
        v_violations := array_append(v_violations,'runtime LOGIN membership is not isolated NOINHERIT/SET-only');
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_namespace namespace
          JOIN pg_roles owner_role ON owner_role.oid=namespace.nspowner
         WHERE namespace.nspname='nexora_private'
           AND owner_role.rolname='nexora_security_owner'
    ) THEN
        v_violations := array_append(v_violations,'nexora_private schema is not owned by nexora_security_owner');
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_class relation
          JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
          JOIN pg_roles owner_role ON owner_role.oid=relation.relowner
         WHERE namespace.nspname='nexora_private'
           AND relation.relname IN ('tenant_context_keys','tenant_contexts')
           AND owner_role.rolname<>'nexora_security_owner'
    ) THEN
        v_violations := array_append(v_violations,'private tenant-context table has an unexpected owner');
    END IF;

    -- Runtime roles cannot own protected objects or create in trusted schemas.
    IF EXISTS (
        SELECT 1 FROM pg_class relation
        JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
        JOIN pg_roles owner_role ON owner_role.oid=relation.relowner
        WHERE namespace.nspname IN ('nexora','nexora_private')
          AND owner_role.rolname=ANY(v_runtime_roles)
    ) THEN
        v_violations := array_append(v_violations,'runtime role owns a protected relation');
    END IF;
    FOREACH v_role IN ARRAY v_runtime_roles LOOP
        IF has_schema_privilege(v_role,'nexora','CREATE')
           OR has_schema_privilege(v_role,'nexora_private','CREATE')
           OR has_schema_privilege(v_role,'public','CREATE') THEN
            v_violations := array_append(v_violations,format('%s can CREATE in a trusted schema',v_role));
        END IF;
    END LOOP;

    -- Every relation carrying tenant_id, including the tenant registry, must
    -- enforce RLS and every permissive policy must bind both read/write paths.
    IF EXISTS (
        SELECT 1
          FROM pg_class relation
          JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND relation.relkind IN ('r','p')
           AND EXISTS (
               SELECT 1 FROM pg_attribute attribute
                WHERE attribute.attrelid=relation.oid
                  AND attribute.attname='tenant_id'
                  AND attribute.attnum>0 AND NOT attribute.attisdropped
           )
           AND (
               NOT relation.relrowsecurity OR NOT relation.relforcerowsecurity
               OR NOT EXISTS (
                   SELECT 1 FROM pg_policy policy
                    WHERE policy.polrelid=relation.oid AND policy.polpermissive
               )
               OR EXISTS (
                   SELECT 1 FROM pg_policy policy
                    WHERE policy.polrelid=relation.oid AND policy.polpermissive
                      AND (
                        (policy.polcmd IN ('*','r','w','d') AND (
                            policy.polqual IS NULL
                            OR pg_get_expr(policy.polqual,policy.polrelid)
                               NOT ILIKE '%nexora_private.current_tenant_id()%'
                        ))
                        OR
                        (policy.polcmd IN ('*','a','w') AND (
                            policy.polwithcheck IS NULL
                            OR pg_get_expr(policy.polwithcheck,policy.polrelid)
                               NOT ILIKE '%nexora_private.current_tenant_id()%'
                        ))
                      )
               )
           )
    ) THEN
        v_violations := array_append(v_violations,'tenant-owned relation lacks complete forced RLS');
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_policy policy
        JOIN pg_class relation ON relation.oid=policy.polrelid
        JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
        WHERE namespace.nspname='nexora'
          AND (COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') ILIKE '%current_setting%'
               OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') ILIKE '%current_setting%')
    ) THEN
        v_violations := array_append(v_violations,'RLS policy trusts a mutable custom GUC');
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc procedure
        JOIN pg_namespace namespace ON namespace.oid=procedure.pronamespace
        WHERE namespace.nspname IN ('nexora','nexora_private')
          AND procedure.prosrc ILIKE '%current_setting(%nexora.tenant_id%'
    ) THEN
        v_violations := array_append(v_violations,'database routine trusts legacy tenant identity GUC');
    END IF;

    -- SECURITY DEFINER functions must pin search_path, have a safe owner and
    -- never be executable by PUBLIC.
    IF EXISTS (
        SELECT 1 FROM pg_proc procedure
        JOIN pg_namespace namespace ON namespace.oid=procedure.pronamespace
        WHERE namespace.nspname IN ('nexora','nexora_private')
          AND procedure.prosecdef
          AND NOT EXISTS (
              SELECT 1 FROM unnest(COALESCE(procedure.proconfig,ARRAY[]::text[])) setting(value)
              WHERE setting.value LIKE 'search_path=pg_catalog%'
          )
    ) THEN
        v_violations := array_append(v_violations,'SECURITY DEFINER routine has an unsafe search_path');
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_proc procedure
        JOIN pg_namespace namespace ON namespace.oid=procedure.pronamespace
        JOIN pg_roles owner_role ON owner_role.oid=procedure.proowner
        WHERE namespace.nspname IN ('nexora','nexora_private')
          AND procedure.prosecdef
          AND (owner_role.rolcanlogin OR owner_role.rolsuper OR owner_role.rolbypassrls)
    ) THEN
        v_violations := array_append(v_violations,'SECURITY DEFINER routine has a privileged or LOGIN owner');
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_proc procedure
          JOIN pg_namespace namespace ON namespace.oid=procedure.pronamespace
          CROSS JOIN LATERAL aclexplode(
              COALESCE(procedure.proacl,acldefault('f',procedure.proowner))
          ) privilege
         WHERE namespace.nspname IN ('nexora','nexora_private')
           AND procedure.prosecdef
           AND privilege.grantee=0
           AND privilege.privilege_type='EXECUTE'
    ) THEN
        v_violations := array_append(v_violations,'SECURITY DEFINER routine is executable by PUBLIC');
    END IF;

    -- The public-series rights catalogue is a global licence register, not a tenant table.
    -- Only the NOLOGIN security owner may append approvals; the ingestion function
    -- owner receives SELECT only, and all runtime roles have no direct table access.
    -- Resolve catalogue objects through pg_catalog rather than to_regclass(),
    -- which requires the low-privilege auditor to hold USAGE on the application schema.
    SELECT relation.oid INTO v_rights_relation_oid
      FROM pg_class relation
      JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
     WHERE namespace.nspname='nexora'
       AND relation.relname='public_series_rights_approvals'
       AND relation.relkind IN ('r','p');
    IF v_rights_relation_oid IS NOT NULL THEN
        IF NOT EXISTS (
            SELECT 1
              FROM pg_class relation
              JOIN pg_roles owner_role ON owner_role.oid=relation.relowner
             WHERE relation.oid=v_rights_relation_oid
               AND owner_role.rolname='nexora_security_owner'
        ) THEN
            v_violations := array_append(v_violations,'public-series rights registry has an unexpected owner');
        END IF;
        IF NOT has_table_privilege('nexora_market_data_owner',v_rights_relation_oid,'SELECT')
           OR has_table_privilege('nexora_market_data_owner',v_rights_relation_oid,'INSERT')
           OR NOT has_table_privilege('nexora_security_owner',v_rights_relation_oid,'INSERT') THEN
            v_violations := array_append(v_violations,'public-series rights registry owner/reader ACL drifted');
        END IF;
        FOREACH v_role IN ARRAY v_runtime_roles LOOP
            IF has_table_privilege(v_role,v_rights_relation_oid,'SELECT')
               OR has_table_privilege(v_role,v_rights_relation_oid,'INSERT')
               OR has_table_privilege(v_role,v_rights_relation_oid,'UPDATE')
               OR has_table_privilege(v_role,v_rights_relation_oid,'DELETE')
               OR has_table_privilege(v_role,v_rights_relation_oid,'TRUNCATE') THEN
                v_violations := array_append(v_violations,format('%s has direct access to public-series rights registry',v_role));
            END IF;
        END LOOP;
        FOREACH v_table IN ARRAY ARRAY[
            'market_observations','market_observation_temporal_provenance',
            'data_entitlements','tenants','instruments'
        ] LOOP
            SELECT relation.oid INTO v_relation_oid
              FROM pg_class relation
              JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
             WHERE namespace.nspname='nexora' AND relation.relname=v_table;
            IF v_relation_oid IS NOT NULL AND (
                has_table_privilege('nexora_market_data_runtime',v_relation_oid,'SELECT')
                OR has_table_privilege('nexora_market_data_runtime',v_relation_oid,'INSERT')
                OR has_table_privilege('nexora_market_data_runtime',v_relation_oid,'UPDATE')
                OR has_table_privilege('nexora_market_data_runtime',v_relation_oid,'DELETE')
                OR has_table_privilege('nexora_market_data_runtime',v_relation_oid,'TRUNCATE')
            ) THEN
                v_violations := array_append(v_violations,format('market-data runtime has direct access to nexora.%s',v_table));
            END IF;
        END LOOP;

        IF NOT EXISTS (
            SELECT 1 FROM pg_trigger
             WHERE tgrelid=v_rights_relation_oid AND NOT tgisinternal
               AND tgname='public_series_rights_version_lock'
               AND tgenabled IN ('O','A')
        ) OR NOT EXISTS (
            SELECT 1 FROM pg_trigger
             WHERE tgrelid=v_rights_relation_oid AND NOT tgisinternal
               AND tgname='public_series_rights_immutable'
               AND tgenabled IN ('O','A')
        ) OR NOT EXISTS (
            SELECT 1 FROM pg_trigger
             WHERE tgrelid=v_rights_relation_oid AND NOT tgisinternal
               AND tgname='public_series_rights_no_truncate'
               AND tgenabled IN ('O','A')
        ) THEN
            v_violations := array_append(v_violations,'public-series rights registry is missing version or append-only triggers');
        END IF;

        SELECT procedure.oid INTO v_function_oid
          FROM pg_proc procedure
          JOIN pg_namespace namespace ON namespace.oid=procedure.pronamespace
         WHERE namespace.nspname='nexora'
           AND procedure.proname='ingest_market_observation_with_temporal_provenance'
           AND procedure.pronargs=22;
        IF v_function_oid IS NULL THEN
            v_violations := array_append(v_violations,'missing database-backed public-series ingestion function');
        ELSE
            IF NOT EXISTS (
                SELECT 1 FROM pg_proc procedure
                JOIN pg_roles owner_role ON owner_role.oid=procedure.proowner
                 WHERE procedure.oid=v_function_oid
                   AND procedure.prosecdef
                   AND owner_role.rolname='nexora_market_data_owner'
                   AND NOT owner_role.rolcanlogin
                   AND NOT owner_role.rolsuper
                   AND NOT owner_role.rolbypassrls
            ) THEN
                v_violations := array_append(v_violations,'public-series ingestion function has an unsafe owner or is not SECURITY DEFINER');
            END IF;
            IF NOT has_function_privilege('nexora_market_data_runtime',v_function_oid,'EXECUTE')
               OR has_function_privilege('nexora_api_runtime',v_function_oid,'EXECUTE')
               OR has_function_privilege('nexora_runtime',v_function_oid,'EXECUTE')
               OR has_function_privilege('nexora_operations_runtime',v_function_oid,'EXECUTE') THEN
                v_violations := array_append(v_violations,'public-series ingestion function EXECUTE ACL drifted');
            END IF;
        END IF;
    END IF;

    -- Context keys and signed assertions are private to the security owner.
    SELECT relation.oid INTO v_relation_oid
      FROM pg_class relation
      JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
     WHERE namespace.nspname='nexora_private' AND relation.relname='tenant_context_keys';
    IF v_relation_oid IS NULL THEN
        v_violations := array_append(v_violations,'missing private tenant_context_keys table');
    ELSE
        -- Verify the schema-level tenant authorization boundary, not just private ACLs.
        IF NOT EXISTS (
            SELECT 1 FROM pg_attribute
             WHERE attrelid=v_relation_oid AND attname='tenant_id'
               AND attnum>0 AND NOT attisdropped
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: context signing keys are not tenant-bound');
        ELSIF NOT EXISTS (
            SELECT 1 FROM pg_attribute
             WHERE attrelid=v_relation_oid AND attname='tenant_id'
               AND attnum>0 AND NOT attisdropped AND attnotnull
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: context key tenant_id must be NOT NULL');
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_attribute
             WHERE attrelid=v_relation_oid AND attname='tenant_id'
               AND atttypid='uuid'::regtype AND attnum>0 AND NOT attisdropped
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: context key tenant_id must be UUID');
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
             WHERE conrelid=v_relation_oid AND contype='p'
               AND pg_get_constraintdef(oid) ILIKE '%(key_id, tenant_id)%'
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: context key primary key must bind key_id and tenant_id');
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
             WHERE conrelid=v_relation_oid AND contype='f'
               AND pg_get_constraintdef(oid) ILIKE '%(tenant_id)%'
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: context key tenant_id must reference tenants');
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_trigger
             WHERE tgrelid=v_relation_oid AND NOT tgisinternal
               AND tgname='tenant_context_key_tenant_immutable'
               AND tgenabled IN ('O','A')
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: context key tenant binding must be immutable');
        END IF;
        IF NOT EXISTS (
            SELECT 1
              FROM pg_class index_class
              JOIN pg_namespace index_namespace ON index_namespace.oid=index_class.relnamespace
             WHERE index_namespace.nspname='nexora_private'
               AND index_class.relname='tenant_context_keys_secret_sha256_uq'
               AND index_class.relkind='i'
               AND EXISTS (
                   SELECT 1 FROM pg_index
                    WHERE indexrelid=index_class.oid AND indisunique AND indisvalid
               )
        ) THEN
            v_violations := array_append(v_violations,'TENANT-KEY-002: tenant context key material must be unique');
        END IF;
        FOREACH v_role IN ARRAY v_runtime_roles LOOP
            IF has_table_privilege(v_role,v_relation_oid,'SELECT')
               OR has_table_privilege(v_role,v_relation_oid,'INSERT')
               OR has_table_privilege(v_role,v_relation_oid,'UPDATE')
               OR has_table_privilege(v_role,v_relation_oid,'DELETE')
               OR has_table_privilege(v_role,v_relation_oid,'TRUNCATE') THEN
                v_violations := array_append(v_violations,format('%s can access private tenant_context_keys',v_role));
            END IF;
        END LOOP;
    END IF;
    SELECT relation.oid INTO v_relation_oid
      FROM pg_class relation
      JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
     WHERE namespace.nspname='nexora_private' AND relation.relname='tenant_contexts';
    IF v_relation_oid IS NULL THEN
        v_violations := array_append(v_violations,'missing private tenant_contexts table');
    ELSE
        FOREACH v_role IN ARRAY v_runtime_roles LOOP
            IF has_table_privilege(v_role,v_relation_oid,'SELECT')
               OR has_table_privilege(v_role,v_relation_oid,'INSERT')
               OR has_table_privilege(v_role,v_relation_oid,'UPDATE')
               OR has_table_privilege(v_role,v_relation_oid,'DELETE')
               OR has_table_privilege(v_role,v_relation_oid,'TRUNCATE') THEN
                v_violations := array_append(v_violations,format('%s can access private tenant_contexts',v_role));
            END IF;
        END LOOP;
    END IF;

    -- Audit ledger is database-append-only for every application runtime role.
    SELECT relation.oid INTO v_relation_oid
      FROM pg_class relation
      JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
     WHERE namespace.nspname='nexora' AND relation.relname='outbox_audit';
    SELECT seq.oid INTO v_sequence_oid
      FROM pg_class seq
      JOIN pg_namespace namespace ON namespace.oid=seq.relnamespace
     WHERE namespace.nspname='nexora' AND seq.relname='outbox_audit_audit_id_seq';
    IF v_relation_oid IS NULL OR v_sequence_oid IS NULL THEN
        v_violations := array_append(v_violations,'missing outbox audit ledger or sequence');
    ELSE
        FOREACH v_role IN ARRAY v_runtime_roles LOOP
            IF has_table_privilege(v_role,v_relation_oid,'INSERT')
               OR has_table_privilege(v_role,v_relation_oid,'UPDATE')
               OR has_table_privilege(v_role,v_relation_oid,'DELETE')
               OR has_table_privilege(v_role,v_relation_oid,'TRUNCATE')
               OR has_sequence_privilege(v_role,v_sequence_oid,'USAGE')
               OR has_sequence_privilege(v_role,v_sequence_oid,'UPDATE') THEN
                v_violations := array_append(v_violations,format('%s can mutate or advance the outbox audit ledger',v_role));
            END IF;
        END LOOP;
    END IF;

    -- All other append-only evidence tables and their serial/identity sequences
    -- must be non-mutable by application runtime roles.
    FOREACH v_role IN ARRAY v_runtime_roles LOOP
        FOREACH v_table IN ARRAY v_append_only_tables LOOP
            SELECT relation.oid INTO v_relation_oid
              FROM pg_class relation
              JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
             WHERE namespace.nspname='nexora' AND relation.relname=v_table;
            IF v_relation_oid IS NULL THEN
                v_violations := array_append(v_violations,format('missing append-only evidence table nexora.%s',v_table));
            ELSIF has_table_privilege(v_role,v_relation_oid,'INSERT')
               OR has_table_privilege(v_role,v_relation_oid,'UPDATE')
               OR has_table_privilege(v_role,v_relation_oid,'DELETE')
               OR has_table_privilege(v_role,v_relation_oid,'TRUNCATE') THEN
                v_violations := array_append(v_violations,format('%s has direct write rights on append-only table %s',v_role,v_table));
            END IF;
        END LOOP;
    END LOOP;
    IF EXISTS (
        SELECT 1
          FROM pg_class seq
          JOIN pg_namespace sequence_ns ON sequence_ns.oid=seq.relnamespace
          JOIN pg_depend dependency
            ON dependency.classid='pg_class'::regclass
           AND dependency.objid=seq.oid
           AND dependency.refclassid='pg_class'::regclass
           AND dependency.deptype IN ('a','i')
          JOIN pg_class table_class ON table_class.oid=dependency.refobjid
          JOIN pg_namespace table_ns ON table_ns.oid=table_class.relnamespace
         WHERE sequence_ns.nspname='nexora'
           AND table_ns.nspname='nexora'
           AND seq.relkind='S'
           AND table_class.relname=ANY(v_append_only_tables)
           AND (
               has_sequence_privilege('nexora_runtime',seq.oid,'USAGE')
               OR has_sequence_privilege('nexora_runtime',seq.oid,'UPDATE')
               OR has_sequence_privilege('nexora_operations_runtime',seq.oid,'USAGE')
               OR has_sequence_privilege('nexora_operations_runtime',seq.oid,'UPDATE')
               OR has_sequence_privilege('nexora_api_runtime',seq.oid,'USAGE')
               OR has_sequence_privilege('nexora_api_runtime',seq.oid,'UPDATE')
               OR has_sequence_privilege('nexora_market_data_runtime',seq.oid,'USAGE')
               OR has_sequence_privilege('nexora_market_data_runtime',seq.oid,'UPDATE')
           )
    ) THEN
        v_violations := array_append(v_violations,'runtime role can advance an append-only evidence sequence');
    END IF;

    -- Verify the narrow worker and operations UPDATE column allow-lists.
    SELECT array_agg(attribute.attname ORDER BY attribute.attname)
      INTO v_actual_columns
      FROM pg_attribute attribute
      JOIN pg_class relation ON relation.oid=attribute.attrelid
      JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
     WHERE namespace.nspname='nexora' AND relation.relname='transactional_outbox'
       AND attribute.attnum>0 AND NOT attribute.attisdropped
       AND has_column_privilege('nexora_runtime',relation.oid,attribute.attnum,'UPDATE');
    IF v_actual_columns IS DISTINCT FROM v_expected_worker_columns THEN
        v_violations := array_append(v_violations,'worker transactional_outbox UPDATE allow-list drifted');
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_attribute attribute
          JOIN pg_class relation ON relation.oid=attribute.attrelid
          JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora' AND relation.relname='transactional_outbox'
           AND attribute.attnum>0 AND NOT attribute.attisdropped
           AND has_column_privilege('nexora_operations_runtime',relation.oid,attribute.attnum,'UPDATE')
    ) THEN
        v_violations := array_append(v_violations,'operations role can UPDATE transactional_outbox');
    END IF;
    SELECT relation.oid INTO v_relation_oid
      FROM pg_class relation
      JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
     WHERE namespace.nspname='nexora' AND relation.relname='outbox_quarantine';
    IF v_relation_oid IS NULL THEN
        v_violations := array_append(v_violations,'missing outbox_quarantine table');
    ELSE
        SELECT array_agg(attribute.attname ORDER BY attribute.attname)
          INTO v_actual_columns
          FROM pg_attribute attribute
         WHERE attribute.attrelid=v_relation_oid
           AND attribute.attnum>0 AND NOT attribute.attisdropped
           AND has_column_privilege('nexora_operations_runtime',v_relation_oid,attribute.attnum,'UPDATE');
        IF v_actual_columns IS DISTINCT FROM v_expected_release_columns THEN
            v_violations := array_append(v_violations,'operations quarantine release UPDATE allow-list drifted');
        END IF;
    END IF;
    IF EXISTS (
        SELECT 1 FROM pg_attribute attribute
         WHERE attribute.attrelid=v_relation_oid
           AND attribute.attname IN ('released_at','released_by','release_evidence_sha256')
           AND attribute.attnum>0 AND NOT attribute.attisdropped
           AND has_column_privilege('nexora_runtime',v_relation_oid,attribute.attnum,'UPDATE')
    ) THEN
        v_violations := array_append(v_violations,'worker role can attest quarantine release');
    END IF;

    -- Tenant-backed views must use invoker rights; materialized views stay
    -- unavailable to runtime roles because they do not carry live RLS semantics.
    IF EXISTS (
        SELECT 1
          FROM pg_class view_class
          JOIN pg_namespace view_ns ON view_ns.oid=view_class.relnamespace
          JOIN pg_rewrite rewrite ON rewrite.ev_class=view_class.oid
          JOIN pg_depend dependency ON dependency.objid=rewrite.oid
          JOIN pg_class base_class ON base_class.oid=dependency.refobjid
          JOIN pg_namespace base_ns ON base_ns.oid=base_class.relnamespace
         WHERE view_ns.nspname='nexora' AND view_class.relkind='v'
           AND base_ns.nspname='nexora'
           AND EXISTS (
               SELECT 1 FROM pg_attribute attribute
                WHERE attribute.attrelid=base_class.oid
                  AND attribute.attname='tenant_id'
                  AND attribute.attnum>0 AND NOT attribute.attisdropped
           )
           AND NOT COALESCE(view_class.reloptions,ARRAY[]::text[])
                   @> ARRAY['security_invoker=true']
    ) THEN
        v_violations := array_append(v_violations,'tenant-backed view does not use security_invoker');
    END IF;
    IF EXISTS (
        SELECT 1
          FROM pg_class relation
          JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora' AND relation.relkind='m'
           AND (
               has_table_privilege('nexora_runtime',relation.oid,'SELECT')
               OR has_table_privilege('nexora_operations_runtime',relation.oid,'SELECT')
               OR has_table_privilege('nexora_api_runtime',relation.oid,'SELECT')
           )
    ) THEN
        v_violations := array_append(v_violations,'runtime role can read a materialized view');
    END IF;

    IF cardinality(v_violations)>0 THEN
        RAISE EXCEPTION 'NEXORA runtime security audit FAILED: %',
            array_to_string(v_violations,'; ')
            USING ERRCODE='P0001';
    END IF;

    RAISE NOTICE 'NEXORA runtime security audit PASSED: tenant RLS, runtime roles, private context, append-only audit and SECURITY DEFINER ACLs';
END
$audit$;
