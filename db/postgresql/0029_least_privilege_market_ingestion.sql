-- NEXORA migration 0029: least-privilege licensed market-data ingestion.
-- The market-data runtime role receives EXECUTE only. A dedicated NOLOGIN owner
-- performs the fixed entitlement check and insert under signed tenant RLS context.

DO $roles$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_market_data_owner') THEN
        CREATE ROLE nexora_market_data_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_market_data_runtime') THEN
        CREATE ROLE nexora_market_data_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
            NOCREATEROLE NOCREATEDB NOREPLICATION;
    END IF;
END
$roles$;

ALTER ROLE nexora_market_data_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;
ALTER ROLE nexora_market_data_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
    NOCREATEROLE NOCREATEDB NOREPLICATION;

GRANT USAGE ON SCHEMA nexora,nexora_private TO nexora_market_data_owner;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_has_scope(text) TO nexora_market_data_owner;
GRANT SELECT ON nexora.tenants,nexora.instruments TO nexora_market_data_owner;
GRANT SELECT ON nexora.data_entitlements TO nexora_market_data_owner;
-- PostgreSQL requires UPDATE privilege on at least one column for SELECT ... FOR SHARE.
-- The function owner is NOLOGIN and the fixed SECURITY DEFINER function never updates it.
GRANT UPDATE (created_at) ON nexora.data_entitlements TO nexora_market_data_owner;
GRANT INSERT ON nexora.market_observations TO nexora_market_data_owner;

CREATE OR REPLACE FUNCTION nexora.ingest_market_observation(
    p_observed_at timestamptz,
    p_observation_id uuid,
    p_instrument_id uuid,
    p_interval_code text,
    p_source_id text,
    p_fetched_at timestamptz,
    p_open numeric,
    p_high numeric,
    p_low numeric,
    p_close numeric,
    p_volume numeric
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path = pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant_text text;
    v_tenant_id uuid;
    v_now timestamptz := clock_timestamp();
    v_entitlement_id uuid;
    v_agreement_hash char(64);
    v_rows integer;
BEGIN
    v_tenant_text := nexora_private.current_tenant_id();
    IF v_tenant_text IS NULL THEN
        RAISE EXCEPTION 'authenticated tenant context is required'
            USING ERRCODE='42501';
    END IF;
    v_tenant_id := v_tenant_text::uuid;
    IF NOT nexora_private.current_has_scope('market_data:write') THEN
        RAISE EXCEPTION 'market_data:write scope is required'
            USING ERRCODE='42501';
    END IF;

    IF p_observed_at IS NULL OR p_observation_id IS NULL OR p_instrument_id IS NULL
       OR p_fetched_at IS NULL
       OR p_interval_code IS NULL OR p_interval_code <> btrim(p_interval_code)
       OR length(p_interval_code) NOT BETWEEN 1 AND 32
       OR p_source_id IS NULL OR p_source_id <> btrim(p_source_id)
       OR length(p_source_id) NOT BETWEEN 1 AND 160
       OR p_fetched_at < p_observed_at OR p_fetched_at > v_now THEN
        RAISE EXCEPTION 'market observation identity or timestamps are invalid'
            USING ERRCODE='22023';
    END IF;

    IF p_open IS NULL OR p_high IS NULL OR p_low IS NULL OR p_close IS NULL
       OR p_volume IS NULL
       OR p_open::text IN ('NaN','Infinity','-Infinity')
       OR p_high::text IN ('NaN','Infinity','-Infinity')
       OR p_low::text IN ('NaN','Infinity','-Infinity')
       OR p_close::text IN ('NaN','Infinity','-Infinity')
       OR p_volume::text IN ('NaN','Infinity','-Infinity')
       OR p_open <= 0 OR p_high <= 0 OR p_low <= 0 OR p_close <= 0
       OR p_volume < 0
       OR p_high < GREATEST(p_open,p_close,p_low)
       OR p_low > LEAST(p_open,p_close,p_high) THEN
        RAISE EXCEPTION 'market observation numeric values are invalid'
            USING ERRCODE='22023';
    END IF;

    SELECT e.entitlement_id,e.agreement_hash
      INTO v_entitlement_id,v_agreement_hash
      FROM nexora.data_entitlements AS e
      JOIN nexora.tenants AS t ON t.tenant_id=e.tenant_id
      JOIN nexora.instruments AS i ON i.instrument_id=p_instrument_id
     WHERE e.tenant_id=v_tenant_id
       AND e.provider_id=p_source_id
       AND i.canonical_symbol=ANY(e.instrument_scope)
       AND e.purpose_scope @> ARRAY['research']::text[]
       AND e.allow_storage
       AND e.territory_code=t.territory_code
       AND e.status='active'
       AND e.valid_from <= v_now
       AND e.valid_until > v_now
       AND e.retention_until IS NOT NULL
       AND e.retention_until > v_now
       AND e.valid_from <= p_fetched_at
       AND e.valid_until > p_fetched_at
       AND e.retention_until > p_fetched_at
     ORDER BY e.valid_until DESC
     LIMIT 1
     FOR SHARE OF e;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    INSERT INTO nexora.market_observations(
        tenant_id,observed_at,observation_id,instrument_id,interval_code,
        source_id,fetched_at,open,high,low,close,volume,quality_status,provenance
    ) VALUES (
        v_tenant_id,p_observed_at,p_observation_id,p_instrument_id,p_interval_code,
        p_source_id,p_fetched_at,p_open,p_high,p_low,p_close,p_volume,'accepted',
        jsonb_build_object(
            'entitlement_id',v_entitlement_id::text,
            'agreement_hash',v_agreement_hash::text,
            'rights_checked_at',v_now,
            'purpose','research'
        )
    )
    ON CONFLICT DO NOTHING;

    GET DIAGNOSTICS v_rows = ROW_COUNT;
    RETURN v_rows = 1;
END
$function$;

GRANT CREATE ON SCHEMA nexora TO nexora_market_data_owner;
ALTER FUNCTION nexora.ingest_market_observation(
    timestamptz,uuid,uuid,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric
) OWNER TO nexora_market_data_owner;
REVOKE CREATE ON SCHEMA nexora FROM nexora_market_data_owner;
REVOKE ALL ON FUNCTION nexora.ingest_market_observation(
    timestamptz,uuid,uuid,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric
) FROM PUBLIC;

GRANT USAGE ON SCHEMA nexora,nexora_private TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
    text,text,text[],integer,xid8,bigint,uuid,text,text
) TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(),
    nexora_private.current_subject_id(),nexora_private.current_has_scope(text)
    TO nexora_market_data_runtime;
GRANT EXECUTE ON FUNCTION nexora.ingest_market_observation(
    timestamptz,uuid,uuid,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric
) TO nexora_market_data_runtime;

COMMENT ON FUNCTION nexora.ingest_market_observation(
    timestamptz,uuid,uuid,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric
) IS 'Atomic tenant-scoped market observation insert; requires market_data:write and an active research/storage entitlement. Runtime role has EXECUTE only.';
