-- NEXORA migration 0028: bind every tenant-context signing key to exactly one tenant.
-- Legacy unbound keys are deliberately NOT mapped. Revoked keys are archived by hash,
-- then their secret material is deleted before tenant-specific provisioning.
CREATE TABLE IF NOT EXISTS nexora_private.tenant_context_key_retirements (
    retirement_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key_id text NOT NULL,
    secret_sha256 text NOT NULL CHECK (secret_sha256 ~ '^[0-9a-f]{64}
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='nexora_private'
           AND table_name='tenant_context_keys' AND column_name='tenant_id'
    ) THEN
        IF EXISTS (
            SELECT 1 FROM nexora_private.tenant_context_keys
             WHERE active=true OR revoked_at IS NULL
        ) THEN
            RAISE EXCEPTION
              'TENANT-KEY-001: active or unrevoked legacy keys exist; revoke them through the controlled key lifecycle before applying migration 0028';
        END IF;
        INSERT INTO nexora_private.tenant_context_key_retirements
            (key_id,secret_sha256,prior_active,prior_revoked_at,retirement_reason)
        SELECT key_id,encode(public.digest(secret,'sha256'),'hex'),
               active,revoked_at,'TENANT-KEY-001 tenant-bound key migration'
          FROM nexora_private.tenant_context_keys;
        DELETE FROM nexora_private.tenant_context_keys;
    END IF;
END;
$preflight$;

ALTER TABLE nexora_private.tenant_context_keys
    ADD COLUMN IF NOT EXISTS tenant_id uuid NOT NULL;
ALTER TABLE nexora_private.tenant_context_keys
    DROP CONSTRAINT tenant_context_keys_pkey;
ALTER TABLE nexora_private.tenant_context_keys
    ADD CONSTRAINT tenant_context_keys_pkey PRIMARY KEY (key_id,tenant_id);
ALTER TABLE nexora_private.tenant_context_keys
    DROP CONSTRAINT IF EXISTS tenant_context_keys_tenant_fk;
ALTER TABLE nexora_private.tenant_context_keys
    ADD CONSTRAINT tenant_context_keys_tenant_fk
    FOREIGN KEY (tenant_id) REFERENCES nexora.tenants(tenant_id)
    ON DELETE RESTRICT;

CREATE OR REPLACE FUNCTION nexora_private.guard_tenant_context_key_tenant()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog
AS $function$
BEGIN
    IF OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
       OR OLD.key_id IS DISTINCT FROM NEW.key_id THEN
        RAISE EXCEPTION 'tenant context key tenant binding is immutable'
            USING ERRCODE='42501';
    END IF;
    RETURN NEW;
END;
$function$;
ALTER FUNCTION nexora_private.guard_tenant_context_key_tenant()
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.guard_tenant_context_key_tenant() FROM PUBLIC;
DROP TRIGGER IF EXISTS tenant_context_key_tenant_immutable ON nexora_private.tenant_context_keys;
CREATE TRIGGER tenant_context_key_tenant_immutable
BEFORE UPDATE OF tenant_id,key_id ON nexora_private.tenant_context_keys
FOR EACH ROW EXECUTE FUNCTION nexora_private.guard_tenant_context_key_tenant();

-- Patch the legacy write-context verifier retained by migration 0024.
DO $write_verifier$
DECLARE
    v_definition text;
    v_old text := 'WHERE key_id=p_key_id AND active=true AND revoked_at IS NULL;';
    v_new text := 'WHERE context_key.key_id=p_key_id AND context_key.tenant_id=p_tenant_id::uuid AND context_key.active=true AND context_key.revoked_at IS NULL;';
BEGIN
    IF to_regprocedure('nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)') IS NULL THEN
        RAISE EXCEPTION 'TENANT-KEY-001: legacy context verifier is missing';
    END IF;
    SELECT pg_get_functiondef('nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'::regprocedure)
      INTO v_definition;
    IF position(v_old IN v_definition)>0 THEN
        v_definition := replace(v_definition,v_old,v_new);
    ELSIF position('WHERE context_key.key_id=p_key_id AND context_key.tenant_id=p_tenant_id::uuid' IN v_definition)=0 THEN
        RAISE EXCEPTION 'TENANT-KEY-001: cannot safely patch legacy context verifier';
    END IF;
    IF position('FROM nexora_private.tenant_context_keys AS context_key' IN v_definition)=0 THEN
        v_definition := replace(v_definition,'FROM nexora_private.tenant_context_keys','FROM nexora_private.tenant_context_keys AS context_key');
    END IF;
    EXECUTE v_definition;
END;
$write_verifier$;

-- Patch read-only assertion verification. The assertion tenant must be a UUID and
-- must match the key's immutable database binding; malformed IDs fail closed.
DO $readonly_verifier$
DECLARE
    v_definition text;
    v_old text := 'WHERE key_id=v_fields[8] AND active=true AND revoked_at IS NULL;';
    v_new text := 'WHERE context_key.key_id=v_fields[8] AND context_key.tenant_id=v_fields[1]::uuid AND context_key.active=true AND context_key.revoked_at IS NULL;';
BEGIN
    SELECT pg_get_functiondef('nexora_private.verified_tenant_context()'::regprocedure)
      INTO v_definition;
    IF position(v_old IN v_definition)>0 THEN
        v_definition := replace(v_definition,v_old,v_new);
    ELSIF position('WHERE context_key.key_id=v_fields[8] AND context_key.tenant_id=v_fields[1]::uuid' IN v_definition)=0 THEN
        RAISE EXCEPTION 'TENANT-KEY-001: cannot safely patch read-only context verifier';
    END IF;
    IF position('FROM nexora_private.tenant_context_keys AS context_key' IN v_definition)=0 THEN
        v_definition := replace(v_definition,'FROM nexora_private.tenant_context_keys','FROM nexora_private.tenant_context_keys AS context_key');
    END IF;
    v_definition := replace(
        v_definition,
        'IF cardinality(v_fields)<>8',
        'IF cardinality(v_fields)<>8 OR v_fields[1] !~* ''^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'''
    );
    EXECUTE v_definition;
END;
$readonly_verifier$;

COMMENT ON COLUMN nexora_private.tenant_context_keys.tenant_id IS
    'Immutable tenant authorization boundary for this signing key; key_id alone never authorizes a tenant.';
),
    prior_active boolean NOT NULL,
    prior_revoked_at timestamptz,
    retired_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    retirement_reason text NOT NULL
);
ALTER TABLE nexora_private.tenant_context_key_retirements OWNER TO nexora_security_owner;
REVOKE ALL ON nexora_private.tenant_context_key_retirements FROM PUBLIC,nexora_runtime,
    nexora_operations_runtime,nexora_api_runtime;

CREATE OR REPLACE FUNCTION nexora_private.reject_tenant_context_key_retirement_mutation()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog
AS $retirement$
BEGIN
    RAISE EXCEPTION 'tenant context key retirement evidence is append-only'
        USING ERRCODE='42501';
END;
$retirement$;
ALTER FUNCTION nexora_private.reject_tenant_context_key_retirement_mutation()
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.reject_tenant_context_key_retirement_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS tenant_context_key_retirement_immutable
    ON nexora_private.tenant_context_key_retirements;
CREATE TRIGGER tenant_context_key_retirement_immutable
BEFORE UPDATE OR DELETE ON nexora_private.tenant_context_key_retirements
FOR EACH ROW EXECUTE FUNCTION nexora_private.reject_tenant_context_key_retirement_mutation();

DO $preflight$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
         WHERE table_schema='nexora_private'
           AND table_name='tenant_context_keys' AND column_name='tenant_id'
    ) AND EXISTS (SELECT 1 FROM nexora_private.tenant_context_keys) THEN
        RAISE EXCEPTION
          'TENANT-KEY-001: legacy unbound keys exist; revoke and remove them through the approved key lifecycle before applying migration 0028';
    END IF;
END
$preflight$;

ALTER TABLE nexora_private.tenant_context_keys
    ADD COLUMN IF NOT EXISTS tenant_id uuid NOT NULL;
ALTER TABLE nexora_private.tenant_context_keys
    DROP CONSTRAINT tenant_context_keys_pkey;
ALTER TABLE nexora_private.tenant_context_keys
    ADD CONSTRAINT tenant_context_keys_pkey PRIMARY KEY (key_id,tenant_id);
ALTER TABLE nexora_private.tenant_context_keys
    DROP CONSTRAINT IF EXISTS tenant_context_keys_tenant_fk;
ALTER TABLE nexora_private.tenant_context_keys
    ADD CONSTRAINT tenant_context_keys_tenant_fk
    FOREIGN KEY (tenant_id) REFERENCES nexora.tenants(tenant_id)
    ON DELETE RESTRICT;

CREATE OR REPLACE FUNCTION nexora_private.guard_tenant_context_key_tenant()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path=pg_catalog
AS $function$
BEGIN
    IF OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
       OR OLD.key_id IS DISTINCT FROM NEW.key_id THEN
        RAISE EXCEPTION 'tenant context key tenant binding is immutable'
            USING ERRCODE='42501';
    END IF;
    RETURN NEW;
END
$function$;
ALTER FUNCTION nexora_private.guard_tenant_context_key_tenant()
    OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora_private.guard_tenant_context_key_tenant() FROM PUBLIC;
DROP TRIGGER IF EXISTS tenant_context_key_tenant_immutable ON nexora_private.tenant_context_keys;
CREATE TRIGGER tenant_context_key_tenant_immutable
BEFORE UPDATE OF tenant_id,key_id ON nexora_private.tenant_context_keys
FOR EACH ROW EXECUTE FUNCTION nexora_private.guard_tenant_context_key_tenant();

-- Patch the legacy write-context verifier retained by migration 0024.
DO $write_verifier$
DECLARE
    v_definition text;
    v_old text := 'WHERE key_id=p_key_id AND active=true AND revoked_at IS NULL;';
    v_new text := 'WHERE context_key.key_id=p_key_id AND context_key.tenant_id=p_tenant_id::uuid AND context_key.active=true AND context_key.revoked_at IS NULL;';
BEGIN
    IF to_regprocedure('nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)') IS NULL THEN
        RAISE EXCEPTION 'TENANT-KEY-001: legacy context verifier is missing';
    END IF;
    SELECT pg_get_functiondef('nexora_private.establish_tenant_context_legacy(text,text,text[],integer,xid8,bigint,uuid,text,text)'::regprocedure)
      INTO v_definition;
    IF position(v_old IN v_definition)>0 THEN
        v_definition := replace(v_definition,v_old,v_new);
    ELSIF position('WHERE context_key.key_id=p_key_id AND context_key.tenant_id=p_tenant_id::uuid' IN v_definition)=0 THEN
        RAISE EXCEPTION 'TENANT-KEY-001: cannot safely patch legacy context verifier';
    END IF;
    IF position('FROM nexora_private.tenant_context_keys AS context_key' IN v_definition)=0 THEN
        v_definition := replace(v_definition,'FROM nexora_private.tenant_context_keys','FROM nexora_private.tenant_context_keys AS context_key');
    END IF;
    EXECUTE v_definition;
END
$write_verifier$;

-- Patch read-only assertion verification. The assertion tenant must be a UUID and
-- must match the key's immutable database binding; malformed IDs fail closed.
DO $readonly_verifier$
DECLARE
    v_definition text;
    v_old text := 'WHERE key_id=v_fields[8] AND active=true AND revoked_at IS NULL;';
    v_new text := 'WHERE context_key.key_id=v_fields[8] AND context_key.tenant_id=v_fields[1]::uuid AND context_key.active=true AND context_key.revoked_at IS NULL;';
BEGIN
    SELECT pg_get_functiondef('nexora_private.verified_tenant_context()'::regprocedure)
      INTO v_definition;
    IF position(v_old IN v_definition)>0 THEN
        v_definition := replace(v_definition,v_old,v_new);
    ELSIF position('WHERE context_key.key_id=v_fields[8] AND context_key.tenant_id=v_fields[1]::uuid' IN v_definition)=0 THEN
        RAISE EXCEPTION 'TENANT-KEY-001: cannot safely patch read-only context verifier';
    END IF;
    IF position('FROM nexora_private.tenant_context_keys AS context_key' IN v_definition)=0 THEN
        v_definition := replace(v_definition,'FROM nexora_private.tenant_context_keys','FROM nexora_private.tenant_context_keys AS context_key');
    END IF;
    v_definition := replace(
        v_definition,
        'IF cardinality(v_fields)<>8',
        'IF cardinality(v_fields)<>8 OR v_fields[1] !~* ''^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'''
    );
    EXECUTE v_definition;
END
$readonly_verifier$;

COMMENT ON COLUMN nexora_private.tenant_context_keys.tenant_id IS
    'Immutable tenant authorization boundary for this signing key; key_id alone never authorizes a tenant.';
